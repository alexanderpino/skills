#!/usr/bin/env python3
"""engine-architect control CLI (stdlib only, Python >= 3.9).

Commands: probe-host, discover-host, discover-providers, infer, prune, init, adopt, validate,
new-adr, extend, escalate, gen-verify, record-m0.

Exit codes: 0 ok, 1 check failed, 2 usage/contract error, 3 escalation required.
All JSON is written deterministically (sort_keys, indent 2, trailing newline). No network access.
Every external program is reached through HostEnv.which()/HostEnv.run() so tests can fake it.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = SKILL_ROOT / "assets" / "schemas"
SKELETON_DIR = SKILL_ROOT / "assets" / "m0_skeleton"
TEMPLATE_DIR = SKILL_ROOT / "assets" / "templates"

EXIT_OK, EXIT_FAIL, EXIT_USAGE, EXIT_ESCALATE = 0, 1, 2, 3

GATES = ["configure", "build", "unit", "sanitizers", "tsan", "replay", "asset_lint", "visual",
         "gpu_validation", "xr_stereo", "perf", "ratchet"]
BLUEPRINTS = ["core-memory-and-cpp23", "jobs-and-threading", "world-ecs-and-lwc", "hal-rhi-and-shaders",
              "frame-graph-and-gpu-driven", "rendering-2d-and-3d", "math-physics-and-determinism",
              "input-haptics-and-xr", "networking-and-multiplayer", "navigation-ai-and-crowds",
              "animation-2d-and-3d", "audio-and-spatial-dsp", "ui-text-and-hud",
              "assets-providers-and-cooker", "gameplay-scripting-and-editor",
              "verification-profiling-and-ci"]
REVIEW_DOMAINS = ["architecture", "qa", "security", "performance"]
ROLES = ["mesh_3d", "skeletal_anim_3d", "texture_paint_3d", "material_pbr", "sprite_2d", "audio_sfx",
         "terrain_world", "pbr_math"]
PLATFORMS = ["windows_x64", "linux_x64", "linux_arm64", "macos_arm64", "ios_arm64", "android_arm64",
             "standalone_xr_android", "ps5", "xbox_series", "switch2", "web_wasm"]
BACKENDS = ["null", "cpu_reference", "lavapipe", "warp", "metal", "native_vulkan", "native_d3d12",
            "null_xr", "monado_headless"]
XR_MODES = ["pcvr_openxr", "standalone_mobile_openxr", "hybrid_flat_and_vr"]
SUBSYSTEMS = ["platform_layer", "gpu_api", "shader_pipeline", "ecs", "physics", "navigation", "animation",
              "audio", "ui", "networking", "scripting", "asset_pipeline", "package_manager",
              "test_framework"]
BASE_GATES = ["configure", "build", "unit", "sanitizers"]
INSTRUCTION_FILES = ["AGENTS.md", "CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md"]
ADR_DIR_FALLBACKS = ["docs/architecture/decisions", "docs/adr", "docs/architecture/adr", ".engine/adr"]
M0_COMMIT_MESSAGE = "M0: walking skeleton (engine-architect)"

# Shared table 2: fallback ladders (rung 0 = default).
LADDERS = {
    "core-memory-and-cpp23": [
        "TLSF + linear frame + per-thread scratch allocators",
        "linear + scratch + std::pmr pools",
        "system allocator behind the tagged IAllocator seam"],
    "jobs-and-threading": [
        "work-stealing job system + continuations",
        "work-stealing + blocking Wait() (never in the render path)",
        "single-thread deterministic scheduler"],
    "world-ecs-and-lwc": [
        "16 KB-chunk archetype ECS",
        "EnTT sparse sets",
        "flat SoA arrays"],
    "hal-rhi-and-shaders": [
        "own capability-queried HAL (D3D12 + Vulkan + Metal)",
        "SDL_GPU",
        "SDL_GPU with compute-free feature subset"],
    "frame-graph-and-gpu-driven": [
        "Work Graphs (SM 6.8)",
        "ExecuteIndirect / multi-draw-indirect GPU culling",
        "CPU culling + instanced draws"],
    "rendering-2d-and-3d": [
        "visibility buffer",
        "deferred",
        "Forward+",
        "single-pass forward"],
    "math-physics-and-determinism": [
        "Jolt / Box2D v3",
        "custom spatial-hash collision scoped to the slice",
        "kinematic-only"],
    "input-haptics-and-xr": [
        "OpenXR 1.1 runtime",
        "OpenXR 1.0 core subset",
        "NullXRBackend flat preview (dev only, ships nothing)"],
    "networking-and-multiplayer": [
        "rollback 8 frames",
        "rollback 4 frames + 2 frames input delay",
        "delay-based lockstep"],
    "navigation-ai-and-crowds": [
        "flow fields + ORCA",
        "per-group A* + steering",
        "per-unit A* at reduced unit count"],
    "animation-2d-and-3d": [
        "motion matching",
        "blend trees",
        "clip state machine"],
    "audio-and-spatial-dsp": [
        "own DSP DAG",
        "miniaudio node graph",
        "miniaudio high-level engine"],
    "ui-text-and-hud": [
        "MSDF text",
        "SDF text",
        "bitmap atlas"],
    "assets-providers-and-cooker": [
        "KTX2 BC7/ASTC via KTX-Software",
        "uncompressed RGBA8 KTX2",
        "raw PNG load (dev builds only)"],
    "gameplay-scripting-and-editor": [
        "out-of-process managed editor over the C ABI",
        "in-engine Dear ImGui editor",
        "data files + hot-reload only"],
    "verification-profiling-and-ci": [
        "lavapipe + sync validation",
        "lavapipe core validation (sync gap recorded as a debt ADR)",
        "CPU reference renderer only (GPU gate must be restored before M_FINAL)"],
}
LADDERS_2D = {
    "rendering-2d-and-3d": ["GPU sprite batching", "CPU-batched quads"],
    "animation-2d-and-3d": ["skeletal 2D", "flipbook"],
}
# Design-family ladders for choices that do not sit on a blueprint's rung-0 ladder (shared table 2 gives the
# server netcode model its own ladder; the others step a chosen design down to the matching table rungs).
# Entry: (profile.subsystems key, regex matched on the lower-cased choice, ladder). A choice equal to a rung text
# sits on that rung; a choice matched only by the regex sits on rung 0 and replaces the rung-0 text.
SERVER_NET_LADDER = ["server-authoritative, client prediction + lag compensation",
                     "server-authoritative, client prediction only (no lag compensation)",
                     "server-authoritative without client prediction"]
MMO_NET_LADDER = ["server-authoritative with interest management, client prediction + lag compensation",
                  "server-authoritative with interest management, client prediction only",
                  "server-authoritative with interest management, no client prediction"]
LOCKSTEP_NET_LADDER = ["deterministic lockstep with input delay (cross-platform determinism)",
                       "delay-based lockstep with a longer turn length"]
DESIGN_LADDERS = [
    ("networking", r"^server-authoritative with interest management", MMO_NET_LADDER),
    ("networking", r"^server-authoritative", SERVER_NET_LADDER),
    ("networking", r"lockstep", LOCKSTEP_NET_LADDER),
    ("navigation", r"^recast/detour", ["Recast/Detour navmesh", "per-group A* + steering on a coarse grid",
                                       "per-unit A* at reduced unit count"]),
    ("navigation", r"^grid a\*", ["grid A* / flow field toward the player", "per-unit grid A* at reduced count"]),
    ("animation", r"hand poses", ["hand poses + two-bone analytic IK", "static hand poses"]),
    ("physics", r"fixed-point hitbox|kinematic-only boxes",
     ["custom fixed-point hitbox/hurtbox collision (bit-exact across platforms)",
      "kinematic-only boxes with strict FP (-ffp-contract=off, /fp:strict)"]),
]
XR_FORWARD_PLUS = "Forward+ with MSAA + multiview stereo"

# Blueprint -> profile.subsystems key whose ADR an escalation supersedes.
BLUEPRINT_SUBSYSTEM = {
    "hal-rhi-and-shaders": "gpu_api", "world-ecs-and-lwc": "ecs", "math-physics-and-determinism": "physics",
    "networking-and-multiplayer": "networking", "navigation-ai-and-crowds": "navigation",
    "animation-2d-and-3d": "animation", "audio-and-spatial-dsp": "audio", "ui-text-and-hud": "ui",
    "assets-providers-and-cooker": "asset_pipeline", "gameplay-scripting-and-editor": "scripting",
}


class CtlError(Exception):
    """Error carrying a process exit code and an optional JSON payload."""

    def __init__(self, message: str, code: int = EXIT_USAGE, payload: dict | None = None):
        super().__init__(message)
        self.code = code
        self.payload = payload


# ----------------------------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------------------------

def utc_now() -> str:
    fixed = os.environ.get("ARCHITECT_CTL_FIXED_UTC")
    if fixed:
        return fixed
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def dumps(obj) -> str:
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(obj), encoding="utf-8")


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CtlError(f"missing file: {path}", EXIT_USAGE)
    except (OSError, ValueError) as exc:
        raise CtlError(f"cannot read JSON {path}: {exc}", EXIT_USAGE)


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def slugify(text: str, limit: int = 48) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (slug[:limit].rstrip("-")) or "change"


def ordered(items, universe):
    seen = set(items)
    return [x for x in universe if x in seen]


def uniq(items):
    out = []
    for item in items:
        if item not in out:
            out.append(item)
    return out


def parse_version(text: str):
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    if not match:
        return None
    return tuple(int(g) if g is not None else 0 for g in match.groups())


def version_str(text: str) -> str:
    ver = parse_version(text)
    return ".".join(str(v) for v in ver) if ver else ""


def sanitize_engine_name(raw: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_]+", "_", raw or "").strip("_")
    if not name or not name[0].isalpha():
        name = "Engine" + name
    if len(name) < 2:
        name = name + "Engine"
    return name[:41]


def engine_slug(name: str) -> str:
    """Lowercase alphanumerics joined by single hyphens (valid as a vcpkg manifest name)."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "engine"


def split_csv(value):
    if not value:
        return []
    return [v.strip() for v in value.split(",") if v.strip()]


# ----------------------------------------------------------------------------------------------
# Restricted JSON-Schema validator
# ----------------------------------------------------------------------------------------------

SCHEMA_KEYWORDS = {"$schema", "$id", "title", "description", "type", "enum", "const", "required",
                   "properties", "additionalProperties", "items", "minItems", "maxItems", "uniqueItems",
                   "minimum", "maximum", "minLength", "pattern", "$ref", "$defs"}
TYPE_NAMES = {"null", "boolean", "integer", "number", "string", "array", "object"}


class SchemaError(Exception):
    """The schema itself uses a construct this validator does not implement."""


def check_schema(schema, where: str = "#") -> None:
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict):
        raise SchemaError(f"{where}: schema must be an object or boolean")
    unknown = sorted(set(schema) - SCHEMA_KEYWORDS)
    if unknown:
        raise SchemaError(f"{where}: unsupported schema keyword(s): {', '.join(unknown)}")
    types = schema.get("type")
    if types is not None:
        for t in (types if isinstance(types, list) else [types]):
            if t not in TYPE_NAMES:
                raise SchemaError(f"{where}: unknown type {t!r}")
    ref = schema.get("$ref")
    if ref is not None and not (isinstance(ref, str) and ref.startswith("#/$defs/")):
        raise SchemaError(f"{where}: only '#/$defs/<name>' references are supported, got {ref!r}")
    for key in ("properties", "$defs"):
        for name, sub in (schema.get(key) or {}).items():
            check_schema(sub, f"{where}/{key}/{name}")
    for key in ("additionalProperties", "items"):
        if key in schema:
            check_schema(schema[key], f"{where}/{key}")
    if "pattern" in schema:
        try:
            re.compile(schema["pattern"])
        except re.error as exc:
            raise SchemaError(f"{where}: bad pattern: {exc}")


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _type_ok(value, t: str) -> bool:
    if t == "null":
        return value is None
    if t == "boolean":
        return isinstance(value, bool)
    if t == "integer":
        return (isinstance(value, int) and not isinstance(value, bool)) or (
            isinstance(value, float) and value.is_integer())
    if t == "number":
        return _is_number(value)
    if t == "string":
        return isinstance(value, str)
    if t == "array":
        return isinstance(value, list)
    if t == "object":
        return isinstance(value, dict)
    return False


def json_equal(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if _is_number(a) and _is_number(b):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(json_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(json_equal(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def validate_instance(instance, schema, root=None, path: str = "$") -> list:
    """Return a list of 'path: message' errors (empty when valid)."""
    root = schema if root is None else root
    if schema is True:
        return []
    if schema is False:
        return [f"{path}: no value is allowed here"]
    errors = []
    if "$ref" in schema:
        name = schema["$ref"][len("#/$defs/"):]
        target = (root.get("$defs") or {}).get(name)
        if target is None:
            return [f"{path}: unresolvable $ref {schema['$ref']}"]
        errors.extend(validate_instance(instance, target, root, path))
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_type_ok(instance, t) for t in types):
            return errors + [f"{path}: expected type {'|'.join(types)}, got {type(instance).__name__}"]
    if "const" in schema and not json_equal(instance, schema["const"]):
        errors.append(f"{path}: must equal {schema['const']!r}")
    if "enum" in schema and not any(json_equal(instance, e) for e in schema["enum"]):
        errors.append(f"{path}: {instance!r} is not one of {schema['enum']}")
    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: shorter than minLength {schema['minLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append(f"{path}: {instance!r} does not match pattern {schema['pattern']}")
    if _is_number(instance):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: {instance} < minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: {instance} > maximum {schema['maximum']}")
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(f"{path}: more than {schema['maxItems']} items")
        if schema.get("uniqueItems"):
            for i in range(len(instance)):
                for j in range(i + 1, len(instance)):
                    if json_equal(instance[i], instance[j]):
                        errors.append(f"{path}: items {i} and {j} are not unique")
        if "items" in schema:
            for i, item in enumerate(instance):
                errors.extend(validate_instance(item, schema["items"], root, f"{path}[{i}]"))
    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path}: missing required property '{key}'")
        props = schema.get("properties", {})
        for key, value in instance.items():
            if key in props:
                errors.extend(validate_instance(value, props[key], root, f"{path}.{key}"))
            elif "additionalProperties" in schema:
                extra = schema["additionalProperties"]
                if extra is False:
                    errors.append(f"{path}: unexpected property '{key}'")
                elif extra is not True:
                    errors.extend(validate_instance(value, extra, root, f"{path}.{key}"))
    return errors


_SCHEMA_CACHE: dict = {}
SCHEMA_FILES = {
    "profile": "profile.schema.json",
    "milestones": "milestones.schema.json",
    "host-capabilities": "host-capabilities.schema.json",
    "host-conventions": "host-conventions.schema.json",
    "content-providers": "content-providers.schema.json",
    "asset-request-brief": "asset-request-brief.schema.json",
}


def load_schema(kind: str) -> dict:
    if kind not in _SCHEMA_CACHE:
        path = SCHEMA_DIR / SCHEMA_FILES[kind]
        schema = load_json(path)
        check_schema(schema, f"{SCHEMA_FILES[kind]}#")
        _SCHEMA_CACHE[kind] = schema
    return _SCHEMA_CACHE[kind]


def schema_errors(kind: str, data) -> list:
    return validate_instance(data, load_schema(kind))


# ----------------------------------------------------------------------------------------------
# Minimal indentation-based YAML subset reader (maps, scalars, '- item' lists, comments)
# ----------------------------------------------------------------------------------------------

def _strip_comment(line: str) -> str:
    out, quote = [], None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out)


def _yaml_scalar(text: str):
    s = text.strip()
    if not s:
        return None
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        return s[1:-1]
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        return [_yaml_scalar(p) for p in inner.split(",") if p.strip()] if inner else []
    if s.startswith("{"):
        return None
    low = s.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~"):
        return None
    if re.fullmatch(r"[-+]?\d+", s):
        return int(s)
    if re.fullmatch(r"[-+]?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d+)?", s):
        return float(s)
    return s


_KEY_RE = re.compile(r"^(\"[^\"]*\"|'[^']*'|[^:'\"]+?)\s*:(?:\s+(.*))?$")


def _yaml_block(lines, i, indent):
    if i >= len(lines):
        return None, i
    if lines[i][1] == "-" or lines[i][1].startswith("- "):
        result = []
        while i < len(lines) and lines[i][0] == indent and (lines[i][1] == "-" or lines[i][1].startswith("- ")):
            item = lines[i][1][1:].strip()
            i += 1
            if not item:
                if i < len(lines) and lines[i][0] > indent:
                    value, i = _yaml_block(lines, i, lines[i][0])
                    result.append(value)
                else:
                    result.append(None)
                continue
            km = _KEY_RE.match(item)
            if km and not item.startswith(("'", '"', "[")):
                entry = {km.group(1).strip("'\""): _yaml_scalar(km.group(2) or "")}
                if i < len(lines) and lines[i][0] > indent:
                    value, i = _yaml_block(lines, i, lines[i][0])
                    if isinstance(value, dict):
                        entry.update(value)
                result.append(entry)
            else:
                result.append(_yaml_scalar(item))
            while i < len(lines) and lines[i][0] > indent:
                i += 1
        return result, i
    result = {}
    while i < len(lines) and lines[i][0] == indent:
        content = lines[i][1]
        km = _KEY_RE.match(content)
        i += 1
        if not km:
            while i < len(lines) and lines[i][0] > indent:
                i += 1
            continue
        key, raw = km.group(1).strip("'\""), (km.group(2) or "").strip()
        if raw in ("|", ">", "|-", ">-", "|+", ">+"):
            parts = []
            while i < len(lines) and lines[i][0] > indent:
                parts.append(lines[i][1])
                i += 1
            result[key] = ("\n" if raw.startswith("|") else " ").join(parts)
        elif raw == "":
            if i < len(lines) and (lines[i][0] > indent or (
                    lines[i][0] == indent and (lines[i][1] == "-" or lines[i][1].startswith("- ")))):
                value, i = _yaml_block(lines, i, lines[i][0])
                result[key] = value
            else:
                result[key] = None
        else:
            result[key] = _yaml_scalar(raw)
        while i < len(lines) and lines[i][0] > indent:
            i += 1
    return result, i


def parse_yaml_subset(text: str):
    """Parse a small YAML subset; unsupported constructs are skipped and the reader never raises."""
    try:
        lines = []
        for raw in (text or "").splitlines():
            expanded = raw.replace("\t", "    ")
            stripped = _strip_comment(expanded).rstrip()
            body = stripped.strip()
            if not body or body.startswith("---") or (set(body) == {"."} and len(body) == 3):
                continue
            lines.append((len(stripped) - len(stripped.lstrip(" ")), body))
        if not lines:
            return {}
        value, _ = _yaml_block(lines, 0, lines[0][0])
        return value if value is not None else {}
    except Exception:  # noqa: BLE001 - the reader must never crash discovery
        return {}


def read_frontmatter(path: Path) -> dict:
    text = read_text(path)
    if not text:
        return {}
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    for end in range(1, len(lines)):
        if lines[end].strip() == "---":
            data = parse_yaml_subset("\n".join(lines[1:end]))
            return data if isinstance(data, dict) else {}
    return {}


def as_str_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if v is not None and str(v).strip()]
    return [p.strip() for p in re.split(r"[,\s]+", str(value)) if p.strip()]


def deep_merge(base, over):
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            out[k] = deep_merge(base.get(k), v) if k in base else v
        return out
    return over


def dig(data, dotted: str):
    cur = data
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


# ----------------------------------------------------------------------------------------------
# Host environment seam (tests replace which/run/filesystem facts)
# ----------------------------------------------------------------------------------------------

class HostEnv:
    def __init__(self, env: dict | None = None):
        self.env = dict(os.environ) if env is None else dict(env)

    def which(self, name: str):
        return shutil.which(name, path=self.env.get("PATH"))

    def run(self, argv, timeout: float = 10.0, cwd=None):
        try:
            proc = subprocess.run(list(argv), capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=timeout, cwd=cwd, env=self.env,
                                  stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            return 127, "", str(exc)
        return proc.returncode, proc.stdout or "", proc.stderr or ""

    def system(self) -> str:
        return platform.system()

    def machine(self) -> str:
        return platform.machine()

    def release(self) -> str:
        return platform.release()

    def cpu_count(self) -> int:
        return os.cpu_count() or 1

    def read_text(self, path):
        return read_text(Path(path))

    def listdir(self, path):
        try:
            return sorted(os.listdir(path))
        except OSError:
            return []

    def exists(self, path) -> bool:
        return Path(path).exists()

    def home(self) -> Path:
        return Path(self.env.get("HOME") or str(Path.home()))

    def python(self) -> str:
        return sys.executable or self.which("python3") or "python3"


# ----------------------------------------------------------------------------------------------
# probe-host
# ----------------------------------------------------------------------------------------------

CXX23_PROBE_SRC = """#include <utility>
enum class Probe : unsigned char { A = 7 };
static_assert(__cplusplus > 202002L, "C++23 mode required");
constexpr int probe_value() {
    if consteval { return std::to_underlying(Probe::A); } else { return 0; }
}
int main() { return probe_value() == 7 ? 0 : 1; }
"""
SANITIZER_PROBE_SRC = "int main() { int* p = new int[2]; p[0] = 1; int r = p[0]; delete[] p; return r - 1; }\n"
COMPILER_CANDIDATES = [("g++", "gcc"), ("clang++", "clang"), ("cl", "msvc"), ("clang-cl", "clang_cl")]
SHADER_TOOLS = ["slangc", "dxc", "glslangValidator", "spirv-cross", "spirv-val"]
CXX23_MIN = {"gcc": (13, 0, 0), "clang": (17, 0, 0), "apple_clang": (16, 0, 0), "msvc": (19, 36, 0),
             "clang_cl": (17, 0, 0)}
SIMD_FLAGS = [("sse2", "sse2"), ("sse4_1", "sse4.1"), ("sse4_2", "sse4.2"), ("avx", "avx"), ("avx2", "avx2"),
              ("fma", "fma"), ("avx512f", "avx512f"), ("asimd", "neon"), ("neon", "neon"), ("sve", "sve")]


def _os_name(system: str) -> str:
    return {"linux": "linux", "windows": "windows", "darwin": "macos"}.get(system.lower(), "other")


def _arch(machine: str) -> str:
    m = machine.lower()
    if m in ("x86_64", "amd64", "x64"):
        return "x86_64"
    if m in ("arm64", "aarch64", "armv8", "arm64e"):
        return "arm64"
    return "other"


def _compile_probe(host: HostEnv, comp: dict, source: str, extra_flags, link: bool) -> bool:
    with tempfile.TemporaryDirectory(prefix="architect-probe-") as tmp:
        src = Path(tmp) / "probe.cpp"
        src.write_text(source, encoding="utf-8")
        if comp["id"] in ("msvc", "clang_cl"):
            argv = [comp["path"], "/nologo", "/EHsc", "/Zc:__cplusplus", *extra_flags, str(src)]
            argv += [f"/Fe{Path(tmp) / 'probe.exe'}"] if link else ["/c", f"/Fo{Path(tmp) / 'probe.obj'}"]
        else:
            argv = [comp["path"], *extra_flags, str(src)]
            argv += ["-o", str(Path(tmp) / "probe.out")] if link else ["-c", "-o", str(Path(tmp) / "probe.o")]
        rc, _, _ = host.run(argv, timeout=60, cwd=tmp)
        return rc == 0


def probe_compilers(host: HostEnv, compile_check: bool) -> list:
    found, seen = [], set()
    for exe, cid in COMPILER_CANDIDATES:
        path = host.which(exe)
        if not path:
            continue
        rc, out, err = host.run([path, "--version"], timeout=10)
        text = (out or "") + "\n" + (err or "")
        real_id = cid
        if cid in ("gcc", "clang"):
            if "apple clang" in text.lower():
                real_id = "apple_clang"
            elif "clang" in text.lower():
                real_id = "clang"
        if cid == "msvc":
            match = re.search(r"Version\s+(\d+\.\d+(?:\.\d+)?)", text)
            ver = version_str(match.group(1)) if match else version_str(text)
        else:
            ver = version_str(text)
        key = (real_id, os.path.realpath(path))
        if key in seen:
            continue
        seen.add(key)
        comp = {"id": real_id, "path": path, "version": ver, "cxx23": False, "cxx23_probe": "not_checked"}
        if compile_check:
            flags = ["/std:c++latest"] if real_id in ("msvc", "clang_cl") else ["-std=c++23"]
            comp["cxx23"] = _compile_probe(host, comp, CXX23_PROBE_SRC, flags, link=False)
            comp["cxx23_probe"] = "compiled"
        elif ver:
            comp["cxx23"] = parse_version(ver) >= CXX23_MIN[real_id]
            comp["cxx23_probe"] = "version_heuristic"
        found.append(comp)
    return found


def probe_sanitizers(host: HostEnv, os_name: str, compilers: list, compile_check: bool) -> dict:
    gnu_like = [c for c in compilers if c["id"] in ("gcc", "clang", "apple_clang")]
    clang_like = [c for c in compilers if c["id"] in ("clang", "apple_clang")]
    result = {"asan": False, "ubsan": False, "tsan": False, "msan": False}
    if compile_check and gnu_like:
        pick = clang_like[0] if clang_like else gnu_like[0]
        for key, flag in (("asan", "address"), ("ubsan", "undefined"), ("tsan", "thread")):
            result[key] = any(_compile_probe(host, c, SANITIZER_PROBE_SRC, [f"-fsanitize={flag}"], link=True)
                              for c in ([pick] + [c for c in gnu_like if c is not pick]))
        linux_clang = [c for c in compilers if c["id"] == "clang"]
        if os_name == "linux" and linux_clang:
            result["msan"] = _compile_probe(host, linux_clang[0], SANITIZER_PROBE_SRC,
                                            ["-fsanitize=memory"], link=True)
        return result
    if os_name in ("linux", "macos") and gnu_like:
        result.update(asan=True, ubsan=True, tsan=True)
        result["msan"] = os_name == "linux" and any(_msan_runtime(host, c) for c in compilers if c["id"] == "clang")
    elif os_name == "windows":
        result["asan"] = any(c["id"] in ("msvc", "clang_cl") for c in compilers)
    return result


def _msan_runtime(host: HostEnv, comp: dict) -> bool:
    """Heuristic without compiling: msan is claimed only when clang's msan runtime library exists."""
    rc, out, _ = host.run([comp["path"], "-print-resource-dir"], timeout=10)
    if rc != 0 or not out.strip():
        return False
    base = out.strip().splitlines()[0]
    for arch in ("x86_64", "aarch64"):
        for cand in (f"{base}/lib/linux/libclang_rt.msan-{arch}.a", f"{base}/lib/{arch}-unknown-linux-gnu/libclang_rt.msan.a",
                     f"{base}/lib/{arch}-pc-linux-gnu/libclang_rt.msan.a"):
            if host.exists(cand):
                return True
    return False


def _tool_entry(host: HostEnv, names, minimum=None, version_args=("--version",)):
    for name in names:
        path = host.which(name)
        if path:
            _, out, err = host.run([path, *version_args], timeout=10)
            ver = version_str((out or "") + "\n" + (err or ""))
            meets = bool(ver) and (minimum is None or parse_version(ver) >= minimum)
            return {"path": path, "version": ver, "meets_min": meets}
    return {"path": None, "version": "", "meets_min": False}


def _cache_line(host: HostEnv, os_name: str, arch: str):
    if os_name == "linux":
        text = host.read_text("/sys/devices/system/cpu/cpu0/cache/index0/coherency_line_size")
        if text and text.strip().isdigit() and int(text.strip()) in (32, 64, 128, 256):
            return int(text.strip()), "sysfs"
    if os_name == "macos":
        rc, out, _ = host.run(["sysctl", "-n", "hw.cachelinesize"], timeout=5)
        if rc == 0 and out.strip().isdigit() and int(out.strip()) in (32, 64, 128, 256):
            return int(out.strip()), "sysctl"
        if arch == "arm64":
            return 128, "arch_default"
    return 64, "arch_default"


def _simd(host: HostEnv, os_name: str, arch: str) -> list:
    if os_name == "linux":
        text = host.read_text("/proc/cpuinfo") or ""
        flags = set()
        for line in text.splitlines():
            if line.lower().startswith(("flags", "features")) and ":" in line:
                flags.update(line.split(":", 1)[1].split())
        if flags:
            return uniq([name for flag, name in SIMD_FLAGS if flag in flags])
    return ["sse2"] if arch == "x86_64" else (["neon"] if arch == "arm64" else [])


def _vulkaninfo(host: HostEnv):
    path = host.which("vulkaninfo")
    if not path:
        return []
    rc, out, _ = host.run([path, "--summary"], timeout=30)
    if rc != 0:
        return []
    devices, cur = [], None
    for line in out.splitlines():
        s = line.strip()
        if re.match(r"^GPU\d+\s*:", s):
            cur = {"name": "", "api": "vulkan", "kind": "unknown"}
            devices.append(cur)
            continue
        if cur is None or "=" not in s:
            continue
        key, value = (p.strip() for p in s.split("=", 1))
        if key == "deviceName":
            cur["name"] = value
        elif key == "deviceType":
            v = value.upper()
            cur["kind"] = ("discrete" if "DISCRETE" in v else "integrated" if "INTEGRATED" in v
                           else "software" if v.endswith("CPU") else "unknown")
    return [d for d in devices if d["name"]]


def _openxr_runtime(host: HostEnv, os_name: str):
    candidates = []
    if host.env.get("XR_RUNTIME_JSON"):
        candidates.append(host.env["XR_RUNTIME_JSON"])
    if os_name == "linux":
        xdg = host.env.get("XDG_CONFIG_HOME") or str(host.home() / ".config")
        candidates += [f"{xdg}/openxr/1/active_runtime.json", "/etc/xdg/openxr/1/active_runtime.json",
                       "/usr/share/openxr/1/active_runtime.json"]
    for cand in candidates:
        text = host.read_text(cand)
        if text is not None:
            return cand, "monado" in text.lower() or "monado" in cand.lower()
    return None, False


def probe_host(host: HostEnv, compile_check: bool = False) -> dict:
    os_name = _os_name(host.system())
    arch = _arch(host.machine())
    line, source = _cache_line(host, os_name, arch)
    compilers = probe_compilers(host, compile_check)
    shader_tools = []
    for tool in SHADER_TOOLS:
        path = host.which(tool)
        if path:
            _, out, err = host.run([path, "--version"], timeout=10)
            shader_tools.append({"id": tool, "path": path, "version": version_str(out + "\n" + err)})
    package_managers = []
    vcpkg = host.which("vcpkg")
    if not vcpkg and host.env.get("VCPKG_ROOT"):
        for exe in ("vcpkg", "vcpkg.exe"):
            cand = Path(host.env["VCPKG_ROOT"]) / exe
            if host.exists(cand):
                vcpkg = str(cand)
                break
    if vcpkg:
        _, out, err = host.run([vcpkg, "version"], timeout=20)
        package_managers.append({"id": "vcpkg", "path": vcpkg, "version": version_str(out + "\n" + err)})
    conan = host.which("conan")
    if conan:
        _, out, err = host.run([conan, "--version"], timeout=20)
        package_managers.append({"id": "conan", "path": conan, "version": version_str(out + "\n" + err)})
    devices = _vulkaninfo(host)
    software = []
    icd_dirs = ["/usr/share/vulkan/icd.d", "/etc/vulkan/icd.d"]
    if any(n.startswith("lvp_icd") and n.endswith(".json") for d in icd_dirs for n in host.listdir(d)) or any(
            "llvmpipe" in d["name"].lower() for d in devices):
        software.append("lavapipe")
    if any("swiftshader" in d["name"].lower() for d in devices):
        software.append("swiftshader")
    if os_name == "windows":
        software.append("warp")
    layer_dirs = ["/usr/share/vulkan/explicit_layer.d", "/etc/vulkan/explicit_layer.d"]
    for var in ("VK_ADD_LAYER_PATH", "VK_LAYER_PATH"):
        layer_dirs += [p for p in (host.env.get(var) or "").split(os.pathsep) if p]
    validation = any("validation" in n.lower() and n.endswith(".json") for d in layer_dirs for n in host.listdir(d))
    moltenvk = False
    if os_name == "macos":
        icd_env = (host.env.get("VK_ICD_FILENAMES") or "") + (host.env.get("VK_DRIVER_FILES") or "")
        moltenvk = "moltenvk" in icd_env.lower() or any(
            host.exists(f"{d}/MoltenVK_icd.json") for d in (
                "/usr/local/share/vulkan/icd.d", "/opt/homebrew/share/vulkan/icd.d", "/usr/local/etc/vulkan/icd.d"))
    runtime, monado = _openxr_runtime(host, os_name)
    backends = ["null", "cpu_reference"]
    if "lavapipe" in software and validation:
        backends.append("lavapipe")
    if os_name == "windows":
        backends.append("warp")
    if os_name == "macos":
        backends.append("metal")
    backends.append("null_xr")
    if monado:
        backends.append("monado_headless")
    return {
        "schema_version": 1,
        "probed_utc": utc_now(),
        "os": {"name": os_name, "version": host.release(), "arch": arch},
        "cpu": {"logical_cores": max(1, int(host.cpu_count())), "cache_line_bytes": line,
                "cache_line_source": source, "simd": _simd(host, os_name, arch)},
        "compilers": compilers,
        "build_tools": {"cmake": _tool_entry(host, ["cmake"], (3, 28, 0)),
                        "ninja": _tool_entry(host, ["ninja", "ninja-build"], (1, 11, 0))},
        "shader_tools": shader_tools,
        "package_managers": package_managers,
        "gpu": {"devices": devices, "software_rasterizers": software, "vulkan_validation_layer": validation,
                "moltenvk": moltenvk},
        "xr": {"openxr_runtime": runtime, "headless_capable": monado},
        "sanitizers": probe_sanitizers(host, os_name, compilers, compile_check),
        "tools": {"git": bool(host.which("git")), "python": host.python(), "flip_cli": bool(host.which("flip"))},
        "verification_backends": ordered(backends, BACKENDS),
    }


# ----------------------------------------------------------------------------------------------
# discover-host (generic host agent-framework detection; read-only except host-conventions.json)
# ----------------------------------------------------------------------------------------------

# Description keywords -> domain. Order matters only for readability; every match is collected.
DOMAIN_KEYWORDS = [
    ("core-memory-and-cpp23", r"allocator|\bmemory\b|c\+\+ ?23|\bcore engine\b|engine core"),
    ("jobs-and-threading", r"\bjobs?\b|job system|fiber|concurren|multithread|threading"),
    ("world-ecs-and-lwc", r"\becs\b|\bentity\b|\bentities\b|data-oriented|streaming|world partition"),
    ("hal-rhi-and-shaders", r"\brhi\b|graphics api|backend|vulkan|direct3d|\bd3d12\b|\bmetal\b|shader pipeline"),
    ("frame-graph-and-gpu-driven", r"render graph|frame graph|gpu-driven|gpu driven"),
    ("rendering-2d-and-3d", r"lighting|shadow|\bpost\b|post-process|graphics features|\bvfx\b|particle|"
                            r"\brendering\b|renderer"),
    ("math-physics-and-determinism", r"physics|simulation|\bmath\b|determinis"),
    ("input-haptics-and-xr", r"\binput\b|\bxr\b|\bvr\b|openxr|\bplatform\b|\bplatforms\b|haptic"),
    ("networking-and-multiplayer", r"network|replication|netcode|\bonline\b|multiplayer"),
    ("navigation-ai-and-crowds", r"ai programmer|navigation|behavio|pathfind|\bnavmesh\b"),
    ("animation-2d-and-3d", r"animation|animator"),
    ("audio-and-spatial-dsp", r"\baudio\b|\bsound\b|\bdsp\b"),
    ("ui-text-and-hud", r"\bui\b|\bhud\b|\bux\b|user interface"),
    ("assets-providers-and-cooker", r"\basset|\bcook|build tool|pipeline"),
    ("gameplay-scripting-and-editor", r"gameplay|scripting|\beditor\b|tools programmer"),
    ("verification-profiling-and-ci", r"\bqa\b|\btest|performance analyst|benchmark|profil|\bci\b"),
    ("architecture", r"architect|technical director|engine authority|lead programmer"),
    ("qa", r"qa lead|\bqa\b|quality assurance|\btester\b"),
    ("security", r"security|anti-cheat|anticheat"),
    ("performance", r"performance|optimi[sz]"),
    ("content", r"\bartist\b|\bart\b|content creat|sound design|level design|\bmodell?er\b|concept art"),
]
PROCESS_SKILL_PURPOSES = [
    ("adr", r"\badr\b|decision"),
    ("code_review", r"review"),
    ("gate_check", r"\bgate"),
    ("story", r"\bstor(?:y|ies)\b"),
    ("test_setup", r"\btest"),
    ("release", r"release"),
    ("change_proposal", r"propos|change"),
]
NO_COMMIT_RE = re.compile(r"no commits? without|do not commit|don't commit|never commit without|"
                          r"never commit unless|must not commit|without (?:explicit )?(?:user )?approval[^.\n]*commit|"
                          r"commit[^.\n]*only (?:when|after|if)[^.\n]*(?:ask|approv|request)", re.I)
AUTOMATION_POLICIES = {"collaborative": ("ask_all", "ask"), "guided": ("ask_major", "ask"),
                       "autonomous": ("auto", "auto"), "unknown": ("auto", "auto")}
ROLE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")
WALK_SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", ".cache", ".vs",
                  "build", "out", "cmake-build-debug", "cmake-build-release"}


def classify_domains(text: str) -> list:
    low = (text or "").lower()
    found = [domain for domain, pattern in DOMAIN_KEYWORDS if re.search(pattern, low)]
    return uniq(found)


def _instruction_files(root: Path) -> list:
    found = []
    for name in INSTRUCTION_FILES:
        path = root / name
        if path.is_file():
            found.append(path)
    imports = []
    for path in found:
        for match in re.finditer(r"(?:^|\s)@([A-Za-z0-9_./-]+\.md)\b", read_text(path) or ""):
            target = (path.parent / match.group(1)).resolve()
            try:
                target.relative_to(root.resolve())
            except ValueError:
                continue
            if target.is_file() and target not in found and target not in imports:
                imports.append(target)
    return found + imports


def _walk_files(root: Path, max_depth: int = 6):
    root_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in WALK_SKIP_DIRS)
        if len(Path(dirpath).parts) - root_depth >= max_depth:
            dirnames[:] = []
        for name in sorted(filenames):
            yield Path(dirpath) / name


def _read_host_config(root: Path):
    cfg_path = None
    for name in ("project.yaml", "project.yml"):
        if (root / name).is_file():
            cfg_path = root / name
            break
    if cfg_path is None:
        return None, {}
    data = parse_yaml_subset(read_text(cfg_path) or "")
    data = data if isinstance(data, dict) else {}
    for name in ("project.local.yaml", "project.local.yml"):
        if (root / name).is_file():
            local = parse_yaml_subset(read_text(root / name) or "")
            if isinstance(local, dict):
                data = deep_merge(data, local)
            break
    return cfg_path, data


def _flatten_perf(value, prefix="") -> dict:
    out = {}
    if isinstance(value, dict):
        for k, v in value.items():
            key = f"{prefix}{k}"
            if isinstance(v, dict):
                out.update(_flatten_perf(v, key + "."))
            elif isinstance(v, bool):
                out[key] = str(v).lower()
            elif isinstance(v, (int, float)):
                out[key] = v
            elif isinstance(v, str):
                out[key] = v
            elif isinstance(v, list):
                out[key] = ", ".join(str(x) for x in v)
    return out


def _str_or_none(value):
    if value is None or isinstance(value, (dict, list)):
        return None
    text = str(value).strip()
    return text or None


def adr_dir_and_glob(root: Path, data: dict) -> tuple:
    configured = _str_or_none(dig(data, "docs.adr_dir"))
    if configured:
        adr_dir = configured.strip("/") or ".engine/adr"
    else:
        adr_dir = next((d for d in ADR_DIR_FALLBACKS[:-1] if (root / d).is_dir()), ADR_DIR_FALLBACKS[-1])
    glob = _str_or_none(dig(data, "docs.adr_glob"))
    if not glob:
        names = [p.name for p in (root / adr_dir).glob("*.md")] if (root / adr_dir).is_dir() else []
        if any(re.match(r"(?i)^adr-\d{3,5}", n) for n in names) or not names:
            glob = "ADR-*.md"
        elif any(re.match(r"^\d{3,5}-", n) for n in names):
            glob = "[0-9][0-9][0-9][0-9]-*.md"
        else:
            glob = "*.md"
    return adr_dir, glob


def _discover_roles(root: Path) -> list:
    roles = []
    agents = root / ".claude" / "agents"
    if not agents.is_dir():
        return roles
    for path in sorted(agents.glob("*.md")):
        fm = read_frontmatter(path)
        name = str(fm.get("name") or path.stem).strip()
        if not ROLE_NAME_RE.match(name):
            name = re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-.") or path.stem
            name = name[:81]
        desc = fm.get("description")
        desc = " ".join(desc) if isinstance(desc, list) else str(desc or "")
        role = {"name": name, "file": rel(path, root), "description": desc.strip(),
                "tools": as_str_list(fm.get("tools")),
                "domains": classify_domains(f"{name.replace('-', ' ')} {desc}")}
        if isinstance(fm.get("model"), str) and fm["model"].strip():
            role["model"] = fm["model"].strip()
        roles.append(role)
    return roles


VENDOR_ROLE_RE = re.compile(r"\b(?:godot|unreal|unity|ue|gdscript|gdextension)\b")
NON_IMPLEMENTER_RE = re.compile(r"\b(?:writer|prototyper|director|producer|designer|artist|manager|tester|"
                                r"community|narrative)\b")
IMPLEMENTER_RE = re.compile(r"\b(?:engineer|programmer|specialist|architect|lead)\b")
VENDOR_HOST_MARKERS = ("project.godot", "*.uproject", "ProjectSettings/ProjectVersion.txt")


def _role_score(role, domain, vendor_host=False):
    """Match strength of a role for a domain: name hits weigh 3, distinct description hits 1 (max 4).
    Engine-vendor roles (Godot/Unreal/Unity) lose 6 on a custom-engine host; non-implementer roles
    (writer, prototyper, director, designer, ...) lose 4 for blueprint domains; review domains favour seniority."""
    pattern = dict(DOMAIN_KEYWORDS)[domain]
    name = role["name"].lower().replace("-", " ").replace("_", " ")
    desc = (role.get("description") or "").lower()
    score = 3 * len(set(re.findall(pattern, name))) + min(4, len(set(re.findall(pattern, desc))))
    if IMPLEMENTER_RE.search(name):
        score += 1
    if not vendor_host and VENDOR_ROLE_RE.search(name):
        score -= 6
    if domain in BLUEPRINTS and NON_IMPLEMENTER_RE.search(name):
        score -= 4
    if domain in REVIEW_DOMAINS:   # reviews go to the most senior matching role
        score += 3 if re.search(r"\b(?:chief|principal|head)\b", name) else \
            2 if re.search(r"\b(?:lead|director)\b", name) else 0
    return score


def _best_role(roles, domain, vendor_host=False):
    candidates = [r for r in roles if domain in r["domains"]]
    if not candidates:
        return None
    candidates.sort(key=lambda r: (-_role_score(r, domain, vendor_host), len(r["domains"]), r["name"]))
    return candidates[0]["name"]


def _is_vendor_host(root: Path) -> bool:
    return any(any(root.glob(marker)) for marker in VENDOR_HOST_MARKERS)


def _discover_rules(root: Path) -> list:
    rules = []
    rules_dir = root / ".claude" / "rules"
    if rules_dir.is_dir():
        for path in sorted(rules_dir.glob("*.md")):
            fm = read_frontmatter(path)
            rules.append({"file": rel(path, root), "paths": as_str_list(fm.get("paths") or fm.get("globs"))})
    return rules


def _discover_process_skills(root: Path) -> list:
    skills = []
    for base in (root / ".claude" / "skills", root / ".agents" / "skills"):
        if not base.is_dir():
            continue
        for skill_md in sorted(base.glob("*/SKILL.md")):
            fm = read_frontmatter(skill_md)
            name = str(fm.get("name") or skill_md.parent.name)
            text = f"{name.replace('-', ' ')} {fm.get('description') or ''}".lower()
            purpose = next((p for p, pattern in PROCESS_SKILL_PURPOSES if re.search(pattern, text)), "other")
            skills.append({"name": name, "dir": rel(skill_md.parent, root), "purpose": purpose})
    return skills


def _change_process(root: Path) -> dict:
    for cand in ("openspec/changes", "openspec", "changes", "proposals"):
        if (root / cand).is_dir():
            return {"kind": "proposal_dir", "path": cand}
    return {"kind": "none", "path": None}


def _session_checkpoint(root: Path, instruction_files) -> str | None:
    for path in _walk_files(root, max_depth=5):
        posix = rel(path, root)
        if path.suffix == ".md" and fnmatch.fnmatch(posix, "*session-state/*.md"):
            return posix
    for path in instruction_files:
        for line in (read_text(path) or "").splitlines():
            if "checkpoint" in line.lower():
                match = re.search(r"([A-Za-z0-9_./-]+\.md)\b", line)
                if match:
                    found = match.group(1)
                    return found[2:] if found.startswith("./") else found
    return None


def _definition_of_done(root: Path, instruction_files) -> dict:
    for path in instruction_files:
        for line in (read_text(path) or "").splitlines():
            match = re.match(r"^\s*#{1,6}\s+(.*definition of done.*?)\s*#*\s*$", line, re.I)
            if match:
                return {"file": rel(path, root), "heading": match.group(1).strip()}
    return {"file": None, "heading": None}


def discover_host(root: Path) -> dict:
    instruction_paths = _instruction_files(root)
    cfg_path, data = _read_host_config(root)
    adr_dir, adr_glob = adr_dir_and_glob(root, data)
    mode = str(dig(data, "modes.automation") or "").strip().lower()
    mode = mode if mode in ("collaborative", "guided", "autonomous") else "unknown"
    platforms = dig(data, "platforms") or dig(data, "platform") or dig(data, "engine.platforms") or dig(
        data, "engine.platform")
    config = {
        "file": rel(cfg_path, root) if cfg_path else None,
        "engine_name": _str_or_none(dig(data, "engine.name")),
        "code_root": _str_or_none(dig(data, "engine.code_root")),
        "test_root": _str_or_none(dig(data, "engine.test_root")),
        "build_cmd": _str_or_none(dig(data, "commands.build")),
        "test_cmd": _str_or_none(dig(data, "commands.test")),
        "adr_dir": adr_dir,
        "adr_glob": adr_glob,
        "automation_mode": mode,
        "performance": _flatten_perf(dig(data, "performance")),
        "platforms": as_str_list(platforms) if not isinstance(platforms, dict) else sorted(platforms),
    }
    write_policy, commit_policy = AUTOMATION_POLICIES[mode]
    if any(NO_COMMIT_RE.search(read_text(p) or "") for p in instruction_paths):
        commit_policy = "ask"
    roles = _discover_roles(root)
    vendor_host = _is_vendor_host(root) or str(dig(data, "engine.name") or "").strip().lower() in (
        "godot", "unity", "unreal", "unreal engine")
    rules = _discover_rules(root)
    return {
        "schema_version": 1,
        "discovered_utc": utc_now(),
        "framework_detected": bool(roles or rules or cfg_path),
        "instruction_files": [rel(p, root) for p in instruction_paths],
        "config": config,
        "policies": {
            "write_policy": write_policy,
            "commit_policy": commit_policy,
            "rollback_strategy": "stash_then_reset",
            "change_process": _change_process(root),
            "session_checkpoint": _session_checkpoint(root, instruction_paths),
            "never_bypass_hooks": True,
        },
        "roles": roles,
        "role_bindings": {bp: _best_role(roles, bp, vendor_host) for bp in BLUEPRINTS},
        "review_roles": {d: _best_role(roles, d, vendor_host) for d in REVIEW_DOMAINS},
        "rules": rules,
        "process_skills": _discover_process_skills(root),
        "definition_of_done": _definition_of_done(root, instruction_paths),
    }


def load_conventions(root: Path) -> dict:
    path = root / ".engine" / "host-conventions.json"
    if path.is_file():
        return load_json(path)
    return discover_host(root)


# ----------------------------------------------------------------------------------------------
# discover-providers (capability-keyword driven; no product names anywhere)
# ----------------------------------------------------------------------------------------------

# role -> (strong, weak) capability keywords. A provider binds on one strong hit or two distinct weak hits,
# so knowledge-only descriptions that merely mention a domain word do not become content providers.
ROLE_KEYWORDS = {
    "mesh_3d": (r"\bmesh(?:es)?\b|3d models?|low-poly|polygon model",
                r"gltf|\bglb\b|\bmodell?ing\b|\bprops?\b"),
    "skeletal_anim_3d": (r"\brig(?:s|ged|ging)?\b|skeletal|skinning|keyframe animation",
                         r"\banimat\w*|\bposes?\b"),
    "texture_paint_3d": (r"texture paint\w*|paint(?:ing|s)? textures?|hand-painted|uv unwrap\w*",
                         r"\btextur\w*|\bpaint\w*|\buvs?\b"),
    "material_pbr": (r"openpbr|materialx|\bmtlx\b|pbr materials?|material graphs?",
                     r"\bmaterials?\b|\bshaders?\b"),
    "sprite_2d": (r"sprite\w*|pixel[- ]art|tileset\w*|tilemap\w*|2d art",
                  r"\btiles?\b|\b2d\b"),
    "audio_sfx": (r"\bsfx\b|foley|sound effects?|sound design",
                  r"\baudio\b|\bsound\w*|\bwav\b"),
    "terrain_world": (r"terrain|heightfield|heightmap|erosion",
                      r"\bwater\b|landscape"),
    "pbr_math": (r"\bbrdf\w*|microfacet|\bbsdf\w*",
                 r"physically[- ]based|\bfresnel\b"),
}
ROLE_FORMATS = {
    "mesh_3d": ["glb", "gltf"], "skeletal_anim_3d": ["glb", "gltf"], "texture_paint_3d": ["png", "exr"],
    "material_pbr": ["openpbr_json", "mtlx"], "sprite_2d": ["png", "atlas_json"], "audio_sfx": ["wav"],
    "terrain_world": ["heightfield_exr", "exr"], "pbr_math": ["reference_formula"],
}
FALLBACK_FORMATS = {
    "mesh_3d": ["glb"], "skeletal_anim_3d": ["glb"], "texture_paint_3d": ["png"], "material_pbr": ["openpbr_json"],
    "sprite_2d": ["png", "atlas_json"], "audio_sfx": ["wav"], "terrain_world": ["heightfield_exr"],
    "pbr_math": ["reference_formula"],
}
KIND_PRIORITY = {"sibling_skill": 80, "mcp_tool": 70, "cli": 60, "agent_role": 50, "procedural_fallback": 0}
OWN_SKILLS = {"engine-architect", "engine-builder"}


def provider_id(prefix: str, name: str) -> str:
    body = re.sub(r"[^a-z0-9_.:-]+", "-", f"{prefix}:{name}".lower()).strip("-")
    return body[:81] or prefix


def classify_roles(text: str) -> dict:
    """role -> (strong_words, weak_words) for every role the text qualifies for."""
    low = (text or "").lower()
    hits = {}
    for role, (strong_re, weak_re) in ROLE_KEYWORDS.items():
        strong = sorted(set(m.group(0).strip() for m in re.finditer(strong_re, low)))
        weak = sorted(set(m.group(0).strip() for m in re.finditer(weak_re, low)) - set(strong))
        if strong or len(weak) >= 2:
            hits[role] = (strong, weak)
    return hits


def _evidence(prefix: str, hit) -> str:
    strong, weak = hit
    parts = []
    if strong:
        parts.append(f"strong: {', '.join(strong)}")
    if weak:
        parts.append(f"weak: {', '.join(weak)}")
    return f"{prefix} matched capability keywords ({'; '.join(parts)})"


def default_skill_dirs(root: Path, host: HostEnv) -> list:
    dirs = [SKILL_ROOT.parent, host.home() / ".claude" / "skills", root / ".claude" / "skills",
            root / ".agents" / "skills"]
    return uniq([d for d in dirs])


def _fallback_binding(role: str) -> dict:
    if role == "pbr_math":
        locator, evidence = "builtin:reference-formulas", "always present: builtin reference formulas"
    else:
        locator, evidence = "tools/asset-pipeline/procedural_assets.py", "always present: procedural generator"
    return {"provider_id": provider_id("procedural", role), "kind": "procedural_fallback", "locator": locator,
            "priority": 0, "formats_out": FALLBACK_FORMATS[role], "verified": False, "evidence": evidence}


def discover_providers(root: Path, host: HostEnv, skills_dirs=None, mcp_manifest=None, cli_candidates=None,
                       conventions=None) -> dict:
    scan_dirs = [Path(d) for d in skills_dirs] if skills_dirs else default_skill_dirs(root, host)
    found = {role: [] for role in ROLES}

    strength = {}

    def add(role, kind, ident, locator, hit, prefix, notes=None):
        binding = {"provider_id": ident, "kind": kind, "locator": locator, "priority": KIND_PRIORITY[kind],
                   "formats_out": ROLE_FORMATS[role], "verified": False, "evidence": _evidence(prefix, hit)}
        if notes:
            binding["notes"] = notes
        if not any(b["provider_id"] == ident for b in found[role]):
            found[role].append(binding)
            strength[(role, ident)] = (len(hit[0]), len(hit[0]) + len(hit[1]))

    for base in scan_dirs:
        if not base.is_dir():
            continue
        for skill_md in sorted(base.glob("*/SKILL.md")):
            fm = read_frontmatter(skill_md)
            name = str(fm.get("name") or skill_md.parent.name)
            if name in OWN_SKILLS or skill_md.parent.name in OWN_SKILLS:
                continue
            desc = fm.get("description") or ""
            for role, hit in classify_roles(f"{name.replace('-', ' ')} {desc}").items():
                add(role, "sibling_skill", provider_id("skill", name), str(skill_md.parent), hit,
                    "SKILL.md name/description")
    if mcp_manifest:
        manifest = load_json(Path(mcp_manifest))
        if not isinstance(manifest, list):
            raise CtlError("--mcp-manifest must be a JSON list of {server, tool, description, input_schema}")
        for entry in manifest:
            if not isinstance(entry, dict) or not entry.get("server") or not entry.get("tool"):
                continue
            text = f"{str(entry['tool']).replace('_', ' ')} {entry.get('description') or ''}"
            for role, hit in classify_roles(text).items():
                add(role, "mcp_tool", provider_id("mcp", f"{entry['server']}.{entry['tool']}"),
                    f"mcp:{entry['server']}/{entry['tool']}", hit, "MCP tool name/description")
    if cli_candidates:
        cands = load_json(Path(cli_candidates))
        if not isinstance(cands, list):
            raise CtlError("--cli-candidates must be a JSON list of executable names or paths")
        for cand in cands:
            if not isinstance(cand, str) or not cand.strip():
                continue
            exe = host.which(cand) or (cand if Path(cand).is_file() else None)
            if not exe:
                continue
            rc, out, err = host.run([exe, "--help"], timeout=5)
            if rc == 127:
                continue
            text = f"{Path(cand).name} {out} {err}"
            for role, hit in classify_roles(text).items():
                add(role, "cli", provider_id("cli", Path(cand).name), exe, hit,
                    f"'{Path(cand).name} --help' output")
    conv = conventions if conventions is not None else load_conventions(root)
    for role_entry in conv.get("roles", []):
        if not any(t.lower() == "write" for t in role_entry.get("tools", [])):
            continue
        for role, hit in classify_roles(role_entry.get("description", "")).items():
            add(role, "agent_role", provider_id("role", role_entry["name"]), role_entry["file"], hit,
                "host role description (tools include Write)", notes=f"delegate as subagent '{role_entry['name']}'")
    roles = {}
    for role in ROLES:
        bindings = sorted(found[role], key=lambda b: (-b["priority"], -strength[(role, b["provider_id"])][0],
                                                      -strength[(role, b["provider_id"])][1], b["provider_id"]))
        roles[role] = {"bindings": bindings + [_fallback_binding(role)]}
    return {
        "schema_version": 1,
        "discovered_utc": utc_now(),
        "sources_scanned": {"skills_dirs": [str(d) for d in scan_dirs],
                            "mcp_manifest": str(mcp_manifest) if mcp_manifest else None,
                            "cli_candidates": str(cli_candidates) if cli_candidates else None},
        "roles": roles,
    }


# ----------------------------------------------------------------------------------------------
# infer: genre table (plan section 5), scope rules, subsystem choices, vertical slice, milestones
# ----------------------------------------------------------------------------------------------

def _g(gid, keywords, dim, tier, tick, fps, det, world, net, blueprints, latency, characters):
    return {"id": gid, "keywords": keywords, "dim": dim, "tier": tier, "tick": tick, "fps": fps,
            "determinism": det, "world_scale": world, "net": net, "blueprints": blueprints,
            "latency_ms": latency, "characters": characters}


R, PHY, ANI, AUD, UI = ("rendering-2d-and-3d", "math-physics-and-determinism", "animation-2d-and-3d",
                        "audio-and-spatial-dsp", "ui-text-and-hud")
NET, NAV, FG, INP, ED = ("networking-and-multiplayer", "navigation-ai-and-crowds", "frame-graph-and-gpu-driven",
                         "input-haptics-and-xr", "gameplay-scripting-and-editor")
FP32, LWC = "bounded_fp32", "large_world_64bit"
# keywords: (phrase, weight). Generic scale words weigh 0.5 so a genre word always wins a tie.
GENRES = [
    _g("2d_arcade", [("arcade", 1), ("maze", 1), ("pac-man", 1), ("pacman", 1), ("pac man", 1), ("breakout", 1),
                     ("asteroids", 1), ("space invaders", 1), ("snake", 0.5), ("retro", 0.5)], "2d", "tier1_indie",
       60, 60, "replay_same_binary", FP32, "none", [R, AUD, UI], 66, True),
    _g("2d_platformer", [("platformer", 1), ("metroidvania", 1), ("pixel", 0.5)], "2d", "tier1_indie", 60, 60,
       "replay_same_binary", FP32, "none", [R, PHY, ANI, AUD, UI], 66, True),
    _g("2d_bullet_hell_roguelike", [("bullet hell", 1), ("bullet-hell", 1), ("shmup", 1), ("roguelike", 1),
                                    ("roguelite", 1), ("twin-stick", 1), ("twin stick", 1)], "2d", "tier1_indie",
       60, 60, "replay_same_binary", FP32, "none", [R, PHY, AUD, UI], 66, False),
    _g("2d_rollback_fighter", [("fighting", 1), ("fighter", 1), ("rollback", 1), ("ggpo", 1)], "2d",
       "tier1_indie", 60, 60, "lockstep_cross_platform", FP32, "rollback_p2p", [INP, NET, PHY, ANI], 50, True),
    _g("2_5d_isometric_arpg", [("isometric", 1), ("arpg", 1), ("action-rpg", 1), ("action rpg", 1),
                               ("diablo-like", 1), ("2.5d", 1)], "2_5d", "tier2_aa", 30, 60,
       "replay_same_binary", FP32, "optional", [R, NAV, ANI, "assets-providers-and-cooker"], 100, True),
    _g("3d_rts_mass_units", [("rts", 1), ("real-time strategy", 1), ("real time strategy", 1), ("units", 0.5),
                             ("10k units", 1)], "3d", "tier2_aa", 30, 60,
       "lockstep_cross_platform", FP32, "lockstep",
       ["jobs-and-threading", "world-ecs-and-lwc", NAV, FG, NET], 150, True),
    _g("3d_competitive_shooter", [("shooter", 1), ("fps", 1), ("arena", 0.5), ("tactical shooter", 1)], "3d",
       "tier2_aa", 64, 144, "replay_same_binary", FP32, "server_auth_prediction", [NET, PHY, INP, FG], 40, True),
    _g("3d_open_world_rpg", [("open world", 1), ("open-world", 1), ("aaa", 0.5), ("rpg", 0.5)], "3d",
       "tier3_aaa", 30, 60, "none", LWC, "none", [R, FG, "world-ecs-and-lwc", NAV, ANI, AUD, UI, ED], 100, True),
    _g("3d_action_adventure", [("third-person", 1), ("third person", 1), ("action-adventure", 1),
                               ("action adventure", 1), ("souls", 1), ("souls-like", 1)], "3d", "tier2_aa", 60, 60,
       "replay_same_binary", FP32, "none", [R, ANI, PHY], 80, True),
    _g("vr_physics_action", [("vr", 0.9), ("openxr", 1), ("quest", 1), ("pcvr", 1), ("6dof", 1)], "3d",
       "tier2_aa", 90, 90, "replay_same_binary", FP32, "none", [INP, PHY, R], 20, False),
    _g("racing_sim", [("racing", 1), ("driving", 1), ("kart", 1)], "3d", "tier2_aa", 120, 60,
       "replay_same_binary", FP32, "optional", [PHY, INP, AUD], 50, False),
    _g("mmo_online_world", [("mmo", 2), ("mmorpg", 2), ("server meshing", 2), ("persistent world", 2)], "3d",
       "tier3_aaa", 20, 60, "none", LWC, "server_auth_interest", [NET, ANI, UI, ED], 150, True),
    _g("puzzle_casual", [("puzzle", 1), ("casual", 0.5), ("match-3", 1), ("match 3", 1), ("card", 0.5)], "2d",
       "tier1_indie", 60, 60, "replay_same_binary", FP32, "none", [R, UI, AUD], 100, False),
]
GENRE_BY_ID = {g["id"]: g for g in GENRES}
TIER_RANK = {"tier1_indie": 1, "tier2_aa": 2, "tier3_aaa": 3}
MULTIPLAYER_RE = r"multiplayer|online|co-op|\bcoop\b|netcode|\bpvp\b|networked"
FEATURE_PATTERNS = {"virtual_geometry": r"nanite|virtual(?:ized)? geometry|cluster lod",
                    "restir": r"restir", "server_meshing": r"server meshing"}


# "quest" is an XR device only with device context; a bare "quest" is an RPG word ("main quest", "side quest").
XR_QUEST_RE = (r"\b(?:meta|oculus)\s+quest\b|\bquest\s*(?:[1-9]s?|pro)\b|"
               r"\bquest\s+(?:headsets?|standalone|vr|hmd)\b|\bstandalone\s+quest\b")
# Phrases whose match needs more than a literal word: numbers count for RTS only when they count units.
KEYWORD_REGEX = {
    "fps": r"(?<![0-9])(?<![0-9] )\bfps\b",
    "quest": XR_QUEST_RE,
    "10k units": r"\b10(?:,?000|k)\s+(?:units|soldiers|troops|agents|armies)\b",
}
# Rate words that make "N Hz" a simulation/network rate, not a display frame rate.
TICK_WORDS = r"(?:sim(?:ulation)?|server|tick|network|net|netcode|physics|update|logic)"
SWITCH_RE = (r"nintendo switch|\bswitch ?2\b|"
             r"\b(?:on|for|to|targeting|and|plus) (?:the |nintendo )?switch\b"
             r"(?! between| to\b| from\b| on\b| off\b| weapons?\b| characters?\b| modes?\b| sides?\b)|"
             r"\b(?:pc|ps5|playstation|xbox|steam|consoles?|mobile)\s*(?:,|/|\+|&)\s*switch\b|"
             r"\bswitch\s*(?:,|/|\+|&|and)\s*(?:pc|ps5|playstation|xbox|steam|mobile)\b")


def _kw_regex(phrase: str) -> str:
    if phrase in KEYWORD_REGEX:
        return KEYWORD_REGEX[phrase]
    return r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])"


def parse_rates(low: str):
    """(fps, tick) stated in the prompt, either may be None.

    "N fps" and "N Hz" set the display frame rate unless a tick word follows ("30 Hz sim tick", "128 Hz server")
    or precedes ("tick rate of 64 Hz", "server at 20 Hz"); those set sim_tick_hz instead.
    """
    fps = tick = None
    for match in re.finditer(r"(\d{2,3})\s*-?\s*(fps|hz)\b", low):
        value, unit = int(match.group(1)), match.group(2)
        after = low[match.end():match.end() + 24]
        before = low[max(0, match.start() - 24):match.start()]
        is_tick = unit == "hz" and (re.match(r"\s*(?:-\s*)?" + TICK_WORDS + r"\b", after) or re.search(
            r"\b" + TICK_WORDS + r"\b(?:\s+(?:rate|rates|step|loop))?\s*(?:of|at|=|:)?\s*$", before))
        if is_tick:
            tick = tick if tick is not None else value
        elif fps is None:
            fps = value
    return fps, tick


def detect_genre(prompt: str):
    low = prompt.lower()
    scores = []
    for order, genre in enumerate(GENRES):
        hits = [kw for kw, _ in genre["keywords"] if re.search(_kw_regex(kw), low)]
        score = sum(w for kw, w in genre["keywords"] if kw in hits)
        scores.append((score, -order, genre["id"], hits))
    scores.sort(reverse=True)
    best = scores[0]
    if best[0] <= 0:
        fallback = "2d_platformer" if re.search(r"\b2d\b", low) else "3d_action_adventure"
        return fallback, f"no genre keyword matched; defaulted to {fallback}"
    return best[2], f"genre keywords matched: {', '.join(best[3])} (score {best[0]:g})"


def _first_int(pattern: str, text: str):
    match = re.search(pattern, text)
    return int(match.group(1)) if match else None


def parse_team_months(prompt: str, team_size=None, months=None):
    low = prompt.lower().replace(",", "")
    team = team_size
    if team is None:
        if re.search(r"\bsolo\b|\bone[- ]person\b|\balone\b", low):
            team = 1
        else:
            team = _first_int(r"team of (\d+)", low)
            if team is None:
                team = _first_int(r"(\d+)[- ]?(?:person|people|devs?\b|developers|engineers|programmers|members)",
                                  low)
    span = months
    if span is None:
        m = re.search(r"(\d+(?:\.\d+)?)\s*months?", low)
        y = re.search(r"(\d+(?:\.\d+)?)\s*years?", low)
        span = float(m.group(1)) if m else (float(y.group(1)) * 12 if y else None)
    if team is not None and team < 1:
        raise CtlError(f"team size must be >= 1 (got {team})", EXIT_USAGE)
    if span is not None and span <= 0:
        raise CtlError(f"timeline in months must be > 0 (got {span:g})", EXIT_USAGE)
    return team, span


def detect_xr(prompt: str, genre_id: str):
    low = prompt.lower()
    wants_xr = genre_id == "vr_physics_action" or bool(
        re.search(r"\bvr\b|openxr|\bxr\b|pcvr|6dof|virtual reality|" + XR_QUEST_RE, low))
    if not wants_xr:
        return "none", []
    standalone = bool(re.search(r"standalone|mobile vr|all-in-one|" + XR_QUEST_RE, low))
    pcvr = bool(re.search(r"pcvr|pc vr|pc-vr|tethered|steam ?vr", low))
    hybrid = bool(re.search(r"flat and vr|flat or vr|flat \+ vr|flat/vr|hybrid|vr and flat|vr or flat|"
                            r"optional vr|vr support|vr mode", low)) or genre_id != "vr_physics_action"
    targets = []
    if pcvr:
        targets.append("pcvr_openxr")
    if standalone:
        targets.append("standalone_mobile_openxr")
    if hybrid:
        targets.append("hybrid_flat_and_vr")
        mode = "hybrid_flat_and_vr"
    elif standalone:
        mode = "standalone_mobile_openxr"
    else:
        mode = "pcvr_openxr"
        if "pcvr_openxr" not in targets:
            targets.append("pcvr_openxr")
    return mode, ordered(targets, XR_MODES)


HOST_PLATFORM_ALIASES = {
    "windows": "windows_x64", "win64": "windows_x64", "win": "windows_x64", "linux": "linux_x64",
    "macos": "macos_arm64", "mac": "macos_arm64", "osx": "macos_arm64", "ios": "ios_arm64",
    "android": "android_arm64", "playstation": "ps5", "playstation5": "ps5", "xbox": "xbox_series",
    "xboxseries": "xbox_series", "switch": "switch2", "web": "web_wasm", "wasm": "web_wasm",
    "webgpu": "web_wasm", "html5": "web_wasm"}


def map_host_platforms(values) -> list:
    """Host config platform names -> profile platform ids (unknown names are ignored)."""
    out = []
    for raw in values or []:
        key = re.sub(r"[^a-z0-9_]", "", str(raw).strip().lower())
        plat = key if key in PLATFORMS else HOST_PLATFORM_ALIASES.get(key.replace("_", ""))
        if plat and plat not in out:
            out.append(plat)
    return out


def host_performance(config: dict | None) -> dict:
    """target_fps / memory_budget_mb from host config performance.* (flattened keys), when stated."""
    perf = (config or {}).get("performance") or {}
    out = {}

    def num(value):
        try:
            return float(str(value).strip().split()[0])
        except (ValueError, IndexError):
            return None
    for key, value in sorted(perf.items()):
        leaf = key.rsplit(".", 1)[-1].lower()
        v = num(value)
        if v is None or v <= 0:
            continue
        if leaf in ("target_fps", "fps", "frame_rate", "framerate", "target_framerate") and "fps" not in out:
            out["fps"] = int(round(v))
        elif leaf in ("frame_budget_ms", "frame_time_ms", "frame_budget") and "fps" not in out:
            out["fps"] = int(round(1000.0 / v))
        elif leaf in ("memory_budget_mb", "memory_mb", "memory_budget", "ram_budget_mb") and "memory" not in out:
            out["memory"] = int(round(v))
    return out


def detect_platforms(prompt: str, xr_targets, base=None) -> list:
    low = prompt.lower()
    plats = list(base) if base else ["windows_x64", "linux_x64"]
    if re.search(r"\bconsoles?\b|current-gen|current gen", low):
        plats += ["ps5", "xbox_series"]
    if re.search(r"\bps5\b|playstation", low):
        plats.append("ps5")
    if re.search(r"\bxbox\b", low):
        plats.append("xbox_series")
    if re.search(SWITCH_RE, low):
        plats.append("switch2")
    if re.search(r"\bmobile\b(?! vr)", low):
        plats += ["android_arm64", "ios_arm64"]
    if re.search(r"\bandroid\b", low):
        plats.append("android_arm64")
    if re.search(r"\bios\b|iphone|ipad", low):
        plats.append("ios_arm64")
    if re.search(r"\bmac\b|macos|apple silicon", low):
        plats.append("macos_arm64")
    if re.search(r"\bweb\b|browser|wasm", low):
        plats.append("web_wasm")
    if "standalone_mobile_openxr" in xr_targets:
        plats.append("standalone_xr_android")
    return ordered(plats, PLATFORMS)


def scope_assessment(tier: str, genre_id: str, team, months, features) -> dict:
    rationale = []
    team_eff = team if team is not None else 1
    months_eff = months if months is not None else 12
    if team is None:
        rationale.append("team size not stated; assumed 1 for the scope check (conservative)")
    if months is None:
        rationale.append("timeline not stated; assumed 12 months for the team-months check")
    team_months = team_eff * months_eff
    heavy = {"virtual_geometry", "restir", "server_meshing"}
    if (tier == "tier3_aaa" or genre_id == "mmo_online_world") and team_eff < 10:
        verdict = "use_existing_engine"
        rationale.append(f"{'MMO' if genre_id == 'mmo_online_world' else 'tier3 AAA'} scope with a team of "
                         f"{team_eff} (< 10): a custom engine will not reach a shippable vertical slice; "
                         f"use an existing engine or cut the scope")
    elif heavy.issubset(features) and team_months < 120:
        verdict = "use_existing_engine"
        rationale.append(f"requested virtual geometry + ReSTIR + server meshing with {team_months:g} "
                         f"team-months (< 120)")
    elif (tier == "tier3_aaa" or genre_id == "mmo_online_world") and team_eff < 30:
        verdict = "reduce_scope"
        rationale.append(f"tier3-class scope with a team of {team_eff} (< 30): cut the slice to the genre core "
                         f"and keep tier3 features capability-gated")
    else:
        verdict = "proceed"
        rationale.append(f"{tier} scope fits a team of {team_eff} over {months_eff:g} months")
    if features:
        rationale.append(f"requested advanced features detected: {', '.join(sorted(features))}")
    out = {"verdict": verdict, "rationale": rationale}
    if team is not None:
        out["team_size"] = int(team)
    if months is not None:
        out["timeline_months"] = months
    return out


def blueprint_ladder(bp: str, dim: str) -> list:
    return (LADDERS_2D.get(bp) if dim == "2d" else None) or LADDERS[bp]


def choice_rung(ladder, choice_text: str):
    """Index of the ladder rung a subsystem choice sits on, else None.

    A rung matches when every word of one of its ' / ' alternatives is present in the choice ("Jolt 5.x" sits on
    "Jolt / Box2D v3"); the longest matching alternative wins ("SDL_GPU with compute-free feature subset" beats
    "SDL_GPU").
    """
    words = set(re.findall(r"[a-z0-9_+*]+", (choice_text or "").lower()))
    best, best_len = None, -1
    for idx, rung in enumerate(ladder):
        for alt in rung.split(" / "):
            need = {w for w in re.findall(r"[a-z0-9_+*]+", alt.lower()) if len(w) > 1}
            if need and need <= words and len(alt) > best_len:
                best, best_len = idx, len(alt)
    return best


EXHAUSTED = "ladder exhausted after this rung; the next escalation blocks the milestone (co_architect mode)"


def real_fallback(text) -> bool:
    """True when a fallback names a design to step to (not 'none ...' / 'ladder exhausted ...')."""
    low = str(text or "").strip().lower()
    return bool(low) and not low.startswith(("none", "ladder exhausted"))


def subsystem_ladder(profile: dict, key: str) -> tuple:
    """(ladder, rung) the profile's design for subsystem `key` actually lives on.

    Order: a design-family ladder (server netcode, lockstep, navmesh, ...) -> the blueprint's shared ladder when
    the choice sits on one of its rungs (an explicit fallback below the last rung is appended) -> the choice
    plus its explicit fallback -> the choice alone (no ladder below it).
    """
    entry = profile["subsystems"][key]
    choice, fb = entry["choice"], entry.get("fallback")
    for k, pattern, ladder in DESIGN_LADDERS:
        if k != key:
            continue
        if choice in ladder:
            return list(ladder), ladder.index(choice)
        if re.search(pattern, choice.lower()):
            out = list(ladder)
            out[0] = choice
            return out, 0
    bp = SUBSYSTEM_LADDER_BP.get(key)
    if bp:
        full = list(blueprint_ladder(bp, profile.get("dimensionality", "3d")))
        found = choice_rung(full, choice)
        if found is not None:
            # keep the canonical rung name so ADR supersession and escalation compare like with like
            if found == len(full) - 1 and real_fallback(fb) and fb not in full:
                full.append(fb)
            return full, found
    return ([choice, fb] if real_fallback(fb) and fb != choice else [choice]), 0


def design_ladder(bp: str, profile: dict | None) -> tuple:
    """(ladder, rung) for a blueprint as designed in the profile; used by milestones, ADRs and escalate.

    fallback_option of a milestone is the rung directly below the chosen design (ladder[rung + 1]), which equals
    rung 1 of the shared table whenever the design sits on rung 0; for designs that start lower (SDL_GPU,
    EnTT, Forward+ for XR, the server netcode model) it is the next rung of the ladder that design is on.
    """
    profile = profile or {}
    dim = profile.get("dimensionality", "3d")
    key = BLUEPRINT_SUBSYSTEM.get(bp)
    if key and key in profile.get("subsystems", {}):
        return subsystem_ladder(profile, key)
    if bp == "rendering-2d-and-3d" and dim != "2d" and profile.get("xr_mode", "none") != "none":
        ladder = list(LADDERS[bp])
        idx = ladder.index("Forward+")
        ladder[idx] = XR_FORWARD_PLUS
        return ladder, idx
    if bp == "input-haptics-and-xr" and profile and profile.get("xr_mode", "none") == "none":
        return [], 0
    return list(blueprint_ladder(bp, dim)), 0


def _choice(text, ladder_bp=None, rung=None, fallback=None, dim="3d"):
    if fallback is None and ladder_bp:
        ladder = (LADDERS_2D.get(ladder_bp) if dim == "2d" else None) or LADDERS[ladder_bp]
        nxt = (rung or 0) + 1
        fallback = ladder[nxt] if nxt < len(ladder) else "none below this rung; escalate to co_architect mode"
    return {"choice": text, "fallback": fallback}


def choose_subsystems(genre: dict, tier: str, dim: str, xr_mode: str, determinism: str, net: str) -> dict:
    gid, t = genre["id"], TIER_RANK[tier]
    s = {}
    s["platform_layer"] = _choice(
        "SDL3 3.4.x (window, input, gamepad haptics, audio device) behind engine_pal" if t < 3 else
        "SDL3 3.4.x (desktop) + native PAL per console behind engine_pal",
        fallback="SDL3 core subset (window, input, timers) with audio and haptics stubbed behind engine_pal")
    own_hal = t == 3 or (t == 2 and FG in genre["blueprints"])
    s["gpu_api"] = _choice("own capability-queried HAL over D3D12 (Agility SDK) + Vulkan 1.3/1.4 + Metal 3"
                           if own_hal else "SDL_GPU (Vulkan / D3D12 / Metal backends)",
                           "hal-rhi-and-shaders", 0 if own_hal else 1)
    if t == 3:
        s["shader_pipeline"] = _choice(
            "HLSL 2021 + DXC (SM 6.6 bindless baseline, SM 6.8 Work Graphs optional) -> DXIL + SPIR-V; "
            "MSL via Metal Shader Converter or SPIRV-Cross",
            fallback="HLSL 2021 + DXC SM 6.6 bindless only (no Work Graphs) -> DXIL + SPIR-V")
    else:
        s["shader_pipeline"] = _choice("Slang -> SPIR-V / DXIL / MSL (one compiler)",
                                       fallback="HLSL 2021 + DXC -> DXIL + SPIR-V; MSL via SPIRV-Cross")
    if t == 3 or gid == "3d_rts_mass_units":
        s["ecs"] = _choice("custom 16 KB-chunk archetype ECS (Flecs 4.1 as the buy option)", "world-ecs-and-lwc", 0)
    elif t == 2:
        s["ecs"] = _choice("EnTT 3.16 sparse sets with owning groups", "world-ecs-and-lwc", 1)
    else:
        s["ecs"] = _choice("EnTT 3.16 sparse sets (flat SoA for bulk entities)", "world-ecs-and-lwc", 1)
    if gid in ("puzzle_casual", "2d_arcade"):
        s["ecs"] = _choice("Flat SoA arrays per entity kind (no ECS library)",
                           fallback="fixed-capacity arrays of plain structs, one array per kind")
    if gid in ("puzzle_casual", "2d_arcade"):
        s["physics"] = _choice("kinematic-only (grid logic, no physics engine)", fallback="none needed")
    elif gid == "2d_rollback_fighter":
        s["physics"] = _choice("custom fixed-point hitbox/hurtbox collision (bit-exact across platforms)",
                               fallback="kinematic-only boxes with strict FP (-ffp-contract=off, /fp:strict)")
    elif gid == "2d_bullet_hell_roguelike":
        s["physics"] = _choice("custom uniform-grid broadphase for bullets + Box2D v3.2 for bodies",
                               "math-physics-and-determinism", 0)
    elif dim == "2d":
        s["physics"] = _choice("Box2D v3.2", "math-physics-and-determinism", 0)
    else:
        extra = " with CROSS_PLATFORM_DETERMINISTIC" if determinism == "lockstep_cross_platform" else ""
        s["physics"] = _choice(f"Jolt 5.x{extra}", "math-physics-and-determinism", 0)
    if gid == "3d_rts_mass_units":
        s["navigation"] = _choice("flow fields + ORCA", "navigation-ai-and-crowds", 0)
    elif gid in ("2_5d_isometric_arpg", "3d_open_world_rpg", "mmo_online_world", "3d_action_adventure",
                 "3d_competitive_shooter"):
        tiled = " + tiled streaming" if t == 3 else ""
        s["navigation"] = _choice(f"Recast/Detour navmesh{tiled}", fallback="per-group A* + steering on a coarse grid")
    elif gid in ("2d_platformer", "2d_bullet_hell_roguelike"):
        s["navigation"] = _choice("grid A* / flow field toward the player", fallback="per-unit grid A* at reduced count")
    else:
        s["navigation"] = _choice("none (no navigation in the slice; seam only)", fallback="none needed")
    if dim == "2d":
        if genre["characters"]:
            s["animation"] = _choice("2D skeletal animation + flipbook effects", "animation-2d-and-3d", 0, dim="2d")
        else:
            s["animation"] = _choice("flipbook sprite animation from PNG+JSON atlases", "animation-2d-and-3d", 1,
                                     dim="2d")
    elif gid == "vr_physics_action":
        s["animation"] = _choice("hand poses + two-bone analytic IK", fallback="static hand poses")
    elif gid == "racing_sim":
        s["animation"] = _choice("none (rigid vehicle transforms only)", fallback="none needed")
    elif t == 3:
        s["animation"] = _choice("motion matching + IK (capability-gated)", "animation-2d-and-3d", 0)
    else:
        s["animation"] = _choice("blend trees + two-bone IK", "animation-2d-and-3d", 1)
    if t == 3:
        s["audio"] = _choice("own DSP DAG (licensed middleware behind a seam permitted by ADR)",
                             "audio-and-spatial-dsp", 0)
    elif t == 2:
        s["audio"] = _choice("miniaudio 0.11.x node graph + own DSP nodes (HRTF when XR)", "audio-and-spatial-dsp", 1)
    else:
        s["audio"] = _choice("miniaudio 0.11.x high-level engine", "audio-and-spatial-dsp", 2,
                             fallback="NullAudio backend (silent; dev builds only)")
    if t == 1:
        s["ui"] = _choice("SDF text + immediate-mode HUD (Dear ImGui 1.92.x for dev UI only)", "ui-text-and-hud", 1)
    else:
        s["ui"] = _choice("MSDF text + retained HUD widgets (Dear ImGui 1.92.x for dev UI only)", "ui-text-and-hud", 0)
    if net == "rollback_p2p":
        s["networking"] = _choice("rollback 8 frames (snapshot + resimulation), P2P over UDP",
                                  "networking-and-multiplayer", 0)
    elif net == "lockstep":
        s["networking"] = _choice(LOCKSTEP_NET_LADDER[0], fallback=LOCKSTEP_NET_LADDER[1])
    elif net == "server_auth_prediction":
        s["networking"] = _choice(SERVER_NET_LADDER[0], fallback=SERVER_NET_LADDER[1])
    elif net == "server_auth_interest":
        s["networking"] = _choice(MMO_NET_LADDER[0], fallback=MMO_NET_LADDER[1])
    else:
        s["networking"] = _choice("none (transport seam only; no netcode in the slice)", fallback="none needed")
    if t == 3:
        s["scripting"] = _choice("out-of-process managed editor over the C ABI + C++ gameplay modules",
                                 "gameplay-scripting-and-editor", 0)
    elif t == 2:
        s["scripting"] = _choice("in-engine Dear ImGui editor + C++ gameplay with hot-reloaded data",
                                 "gameplay-scripting-and-editor", 1)
    else:
        s["scripting"] = _choice("C++ gameplay + data files with hot-reload", "gameplay-scripting-and-editor", 2,
                                 fallback="C++ gameplay only; rebuild to iterate")
    ds = " + DirectStorage 1.4 (GDeflate / Zstd) on Windows" if t == 3 else ""
    src = "PNG+JSON atlases" if dim == "2d" else "glTF 2.0 via cgltf + meshoptimizer 1.0, PNG"
    if t == 1 and dim == "2d":
        s["asset_pipeline"] = _choice("PNG sprites packed into atlases + WAV/OGG audio + JSON level data, "
                                      "BLAKE3-keyed DDC (KTX2 only once texture memory exceeds a quarter of the "
                                      "budget)", fallback="raw RGBA8 blobs written by the cooker")
    else:
        s["asset_pipeline"] = _choice(f"{src} -> KTX2 BC7/ASTC via KTX-Software 4.4, BLAKE3-keyed DDC{ds}",
                                      "assets-providers-and-cooker", 0)
    s["package_manager"] = _choice("CMake >= 3.28 + CMakePresets.json + vcpkg manifest mode with builtin-baseline",
                                   fallback="CMake FetchContent pinned to exact commits (no binary cache)")
    s["test_framework"] = _choice("in-repo zero-dependency harness at M0; GoogleTest via vcpkg from M1 by ADR",
                                  fallback="in-repo harness only (no external test framework)")
    view = {"subsystems": s, "dimensionality": dim}
    for key in s:
        ladder, rung = subsystem_ladder(view, key)
        if rung + 1 < len(ladder):
            s[key]["fallback"] = ladder[rung + 1]
    return s


def _c(metric, comparator, value, unit):
    return {"metric": metric, "comparator": comparator, "value": value, "unit": unit}


def vertical_slice(gid: str, budget: float, tick: int, fps: int) -> dict:
    frame = _c("frame_time_p99", "<=", budget, "ms")
    allocs = _c("hot_path_allocations_per_frame", "==", 0, "count")
    slices = {
        "2d_platformer": ("Three-screen platformer level", "Tilemap level with run, jump and wall-jump traversal, "
                          "pickups and an exit door, replayed headless from a recorded input script.",
                          ["load the tilemap level and atlas", "run, jump and wall-jump across 3 screens",
                           "collect 10 pickups", "reach the exit door", "replay the input script and compare hashes"],
                          [frame, allocs, _c("replay_hash_mismatches_over_10000_ticks", "==", 0, "count"),
                           _c("draw_calls_per_frame", "<=", 50, "count")], ["sprite_2d", "audio_sfx"]),
        "2d_bullet_hell_roguelike": ("Bullet-hell arena wave", "One procedurally seeded arena wave with dense bullet "
                                     "patterns, enemy swarm and a replay-verified seed.",
                                     ["seed the run with a fixed seed", "spawn 200 enemies and emit bullet patterns",
                                      "hold 5000 simultaneous bullets for 600 frames", "clear the wave",
                                      "replay 10000 ticks and compare state hashes"],
                                     [_c("simultaneous_bullets", ">=", 5000, "count"),
                                      _c("simultaneous_enemies", ">=", 200, "count"), frame, allocs,
                                      _c("replay_hash_mismatches_over_10000_ticks", "==", 0, "count")],
                                     ["sprite_2d", "audio_sfx"]),
        "2d_rollback_fighter": ("Rollback versus match", "Two-character versus round over a simulated lossy link "
                                "with 8-frame rollback and bit-exact state.",
                                ["start two local peers over a simulated link", "inject 150 ms synthetic jitter",
                                 "play a scripted 3-round match", "compare per-tick checksums across peers",
                                 "measure save + load state cost"],
                                [_c("rollback_window_frames", ">=", 8, "frames"),
                                 _c("synthetic_jitter_tolerated", ">=", 150, "ms"),
                                 _c("desyncs_over_100000_ticks", "==", 0, "count"),
                                 _c("save_plus_load_state", "<=", 1, "ms"), frame],
                                ["sprite_2d", "audio_sfx"]),
        "2_5d_isometric_arpg": ("Isometric dungeon clear", "One dungeon floor with a navmesh-driven enemy pack, "
                                "skill casts and loot drops.",
                                ["load the dungeon floor", "spawn 300 enemies on the navmesh",
                                 "fight through with 4 skills", "collect loot", "exit the floor"],
                                [_c("active_enemies", ">=", 300, "count"),
                                 _c("navigation_update_300_agents", "<=", 2, "ms"), frame, allocs],
                                ["mesh_3d", "skeletal_anim_3d", "material_pbr", "texture_paint_3d", "audio_sfx"]),
        "3d_rts_mass_units": ("10000-unit lockstep battle", "Two armies of mass units on a flow-field map, "
                              "simulated in deterministic lockstep across two peers.",
                              ["load the battle map", "spawn 10000 units", "issue scripted move and attack orders",
                               "simulate at 30 Hz on 8 workers", "compare lockstep checksums across 2 peers"],
                              [_c("simulated_units", ">=", 10000, "count"),
                               _c("sim_tick_time_8_workers", "<=", 10, "ms"), _c("sim_tick_rate", "==", tick, "Hz"),
                               _c("lockstep_checksum_mismatches_2_peers", "==", 0, "count"), frame],
                              ["mesh_3d", "material_pbr", "terrain_world"]),
        "3d_competitive_shooter": ("Arena match with bots", "One arena map with server-authoritative bots, client "
                                   "prediction and lag-compensated hit registration.",
                                   ["start a headless server and 2 clients", "spawn 10 bots",
                                    "inject 100 ms RTT on the clients", "play a scripted 2-minute match",
                                    "compare server and client hit results"],
                                   [frame, _c("server_tick_rate", "==", tick, "Hz"),
                                    _c("hit_registration_mismatches_at_100ms_rtt", "==", 0, "count"),
                                    _c("prediction_corrections_per_minute", "<=", 5, "count"), allocs],
                                   ["mesh_3d", "skeletal_anim_3d", "material_pbr", "audio_sfx"]),
        "3d_open_world_rpg": ("Streamed open-world traversal", "Ground traversal across a 4 km2 streamed region "
                              "with camera-relative rendering and large-world coordinates.",
                              ["load the region manifest", "traverse a scripted 4 km2 path",
                               "stream cells in and out", "teleport to 10 km from the origin",
                               "measure position precision and hitches"],
                              [_c("streamed_area", ">=", 4, "km2"), frame,
                               _c("streaming_hitches_over_33ms", "==", 0, "count"),
                               _c("camera_relative_position_error_at_10km", "<=", 1, "mm")],
                              ["mesh_3d", "skeletal_anim_3d", "material_pbr", "texture_paint_3d", "terrain_world",
                               "audio_sfx"]),
        "3d_action_adventure": ("Third-person combat encounter", "Third-person traversal and melee encounter "
                                "against an enemy group with animation blending.",
                                ["load the encounter level", "traverse with the third-person camera",
                                 "fight 20 enemies", "finish the encounter"],
                                [frame, _c("active_enemies", ">=", 20, "count"), allocs,
                                 _c("replay_hash_mismatches_over_10000_ticks", "==", 0, "count")],
                                ["mesh_3d", "skeletal_anim_3d", "material_pbr", "audio_sfx"]),
        "vr_physics_action": ("Two-handed physics sandbox", "Standalone-profile VR room with physics props, "
                              "two-handed grabs and late-latched poses, verified headless in stereo.",
                              ["start the headless XR session", "spawn 50 dynamic props",
                               "run the scripted two-handed grab sequence", "capture both eyes",
                               "measure pose latency and frame time"],
                              [_c("frame_time_p99_standalone_profile", "<=", budget, "ms"),
                               _c("pose_late_latch_latency", "<=", 20, "ms"),
                               _c("dynamic_props_two_handed_grab_stable", ">=", 50, "count"),
                               _c("stereo_ssim_per_eye", ">=", 0.98, "ratio")],
                              ["mesh_3d", "material_pbr", "audio_sfx"]),
        "racing_sim": ("Single-track time trial", "One lap with AI opponents, high-rate vehicle physics and "
                       "replay verification.",
                       ["load the track", "spawn 8 AI cars", "run a scripted lap at 120 Hz physics",
                        "replay the lap and compare hashes"],
                       [frame, _c("physics_tick_rate", "==", tick, "Hz"),
                        _c("replay_hash_mismatches_over_10000_ticks", "==", 0, "count"),
                        _c("ai_cars", ">=", 8, "count")],
                       ["mesh_3d", "material_pbr", "terrain_world", "audio_sfx"]),
        "mmo_online_world": ("Single-zone soak", "One zone with simulated clients, interest management and a "
                             "server-authoritative simulation.",
                             ["start the zone server", "connect 500 simulated clients", "run scripted movement for "
                              "10 minutes", "measure tick time and per-client bandwidth"],
                             [_c("simulated_clients", ">=", 500, "count"), _c("server_tick_time", "<=", 50, "ms"),
                              _c("bandwidth_per_client", "<=", 64, "kbps"), frame],
                             ["mesh_3d", "skeletal_anim_3d", "material_pbr", "terrain_world"]),
        "2d_arcade": ("Maze chase loop", "One tile maze with the player, four grid-pathing chasers and pellets, "
                      "driven by a scripted 3-minute input replay.",
                      ["load the tile maze", "replay 3 minutes of scripted input", "step chasers on the tile grid",
                       "replay and compare state hashes"],
                      [frame, allocs, _c("replay_hash_mismatches", "==", 0, "count")],
                      ["sprite_2d", "audio_sfx"]),
        "puzzle_casual": ("Match-3 board loop", "One 8x8 board with swaps, cascades and a scripted 100-move session.",
                          ["load the 8x8 board", "apply 100 scripted swaps", "resolve cascades",
                           "replay and compare board hashes"],
                          [frame, _c("cascade_resolution", "<=", 1, "ms"), allocs,
                           _c("replay_hash_mismatches", "==", 0, "count")],
                          ["sprite_2d", "audio_sfx"]),
    }
    name, desc, steps, acceptance, assets = slices[gid]
    return {"name": name, "description": desc, "scenario_steps": steps, "acceptance": acceptance,
            "assets_required": ordered(assets, ROLES)}


NO_LADDER = "none: no fallback ladder; escalate hands the milestone to co_architect mode"


def _milestone(mid, title, goal, blueprints, gates, deliverables, depends, capabilities=(), owner="engine-builder",
               check_cmd="python3 scripts/verify.py", profile=None):
    first = blueprints[0] if blueprints else None
    fallback = NO_LADDER
    if first:
        ladder, rung = design_ladder(first, profile)
        fallback = ladder[rung + 1] if rung + 1 < len(ladder) else NO_LADDER
    return {"id": mid, "title": title, "goal": goal, "status": "pending", "owner_skill": owner,
            "depends_on": list(depends), "required_blueprints": list(blueprints),
            "required_capabilities": ordered(capabilities, ROLES), "deliverables": list(deliverables),
            "gates": ordered(gates, GATES), "headless_check_cmd": f"{check_cmd} --milestone {mid}",
            "attempts": 0, "max_attempts": 3, "base_commit": None, "fallback_option": fallback,
            "fallback_history": [], "evidence": None}


# ----------------------------------------------------------------------------------------------
# reference-architecture catalog: prune the superset instead of re-researching it
# ----------------------------------------------------------------------------------------------

CATALOG_PATH = SKILL_ROOT / "assets" / "catalog" / "engine-reference-architecture.json"
TIER3_ONLY_MODULES = ("work_graphs", "virtual_geometry", "motion_matching", "server_meshing")


def load_catalog(path: Path | None = None) -> dict:
    p = path or CATALOG_PATH
    if not p.is_file():
        raise CtlError(f"reference-architecture catalog not found at {p}", EXIT_FAIL)
    return json.loads(p.read_text(encoding="utf-8"))


def prune_profile(profile: dict, catalog: dict | None = None, no_skeleton: bool = False) -> dict:
    """Evaluate the catalog for one profile (references/reference-architecture.md section 4).

    Axes first (forces, exclusions, requires, gates, constraints), then module include/exclude rules, then the
    dependency closure. Returns per-module status (kept | seam_only | crossed_off), the effective tier default of
    every kept module, the derived net_model, gates, axis constraints and conflicts.
    """
    cat = catalog or load_catalog()
    ords = {a["id"]: {v["value"]: v["ordinal"] for v in a["values"]} for a in cat["axes"]}
    nm_axis = next(a for a in cat["axes"] if a["derived"])
    choice = (profile.get("subsystems", {}).get("networking", {}).get("choice") or "").lower()
    kw = next((k["value"] for k in nm_axis["choice_keywords"] if k["contains"] in choice), None)
    net_model = choice if choice in ords["net_model"] else kw or nm_axis["genre_defaults"].get(profile["genre"], "none")

    def value_of(field):
        if field == "net_model":
            return net_model
        node = profile
        for part in field.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        return node

    def match(c):
        v, op, want = value_of(c["field"]), c["op"], c["value"]
        if isinstance(v, list):
            return {"eq": want in v, "ne": want not in v, "in": bool(set(v) & set(want))}[op]
        if op in ("gte", "lte"):
            o = ords[c["field"]]
            return o[v] >= o[want] if op == "gte" else o[v] <= o[want]
        return {"eq": v == want, "ne": v != want, "in": v in want}[op]

    def any_group(groups):
        return any(all(match(c) for c in g) for g in groups)

    axis_values, forced, axis_out, gates, conflicts, constraints = {}, set(), set(), set(), [], []
    for a in cat["axes"]:
        val = axis_values[a["id"]] = net_model if a["derived"] else value_of(a["profile_field"])
        av = next((x for x in a["values"] if x["value"] == val), None)
        if av is None:
            conflicts.append(f"axis {a['id']}: profile value {val!r} is not in the catalog")
            continue
        forced |= set(av["forces_modules"])
        axis_out |= set(av["excludes_modules"])
        gates |= set(av["adds_gates"])
        constraints += [f"{a['id']}={val}: {c}" for c in av.get("constraints", [])]
        conflicts += [f"{a['id']}={val} requires {c['field']} {c['op']} {c['value']}" for c in av["requires"]
                      if not match(c)]
    skeleton = profile.get("origin") == "greenfield" and not no_skeleton
    tier = profile["scale_tier"]
    status, default = {}, {}
    for m in cat["modules"]:
        out = m["id"] in axis_out or any_group(m["exclude_when"])
        keep = m["id"] in forced or m["include"]["always"] or any_group(m["include"]["when"])
        if out and m["id"] in forced:
            conflicts.append(f"{m['id']} is forced by an axis and excluded")
        not_kept = "seam_only" if m["milestone_hint"]["m0_seam"] and skeleton else "crossed_off"
        status[m["id"]] = "kept" if keep and not out else not_kept
        default[m["id"]] = next((d for d in m["conditional_defaults"]
                                 if tier in d["tiers"] and any_group(d["when"])), m["tier_defaults"][tier])
    by_id = {m["id"]: m for m in cat["modules"]}
    for m in cat["modules"]:
        if status[m["id"]] != "kept":
            continue
        gates |= set(m["gates"])
        conflicts += [f"{m['id']} needs {d} ({status[d]})" for d in m["depends_on"] if status[d] != "kept"]
    if profile.get("origin") != "brownfield":
        gates.discard("ratchet")
    kept = [i for i in status if status[i] == "kept"]
    kept_bps = sorted({(default[i] or {}).get("built_by") or by_id[i]["blueprint"] for i in kept})
    return {
        "schema_version": 1,
        "catalog_version": cat.get("catalog_version"),
        "axis_values": axis_values,
        "status": status,
        "kept": kept,
        "seam_only": [i for i in status if status[i] == "seam_only"],
        "crossed_off": [i for i in status if status[i] == "crossed_off"],
        "kept_blueprints": kept_bps,
        "built_by": {i: default[i]["built_by"] for i in kept if (default[i] or {}).get("built_by")},
        "blueprint_of": {i: (default[i] or {}).get("built_by") or by_id[i]["blueprint"] for i in kept},
        "defaults": {i: {k: default[i][k] for k in ("choice", "library", "version_pin") if k in default[i]}
                     for i in kept if default[i]},
        "gates": sorted(gates),
        "constraints": constraints,
        "conflicts": conflicts,
        "content": {k: profile.get("performance", {}).get(k) for k in
                    ("content_residency", "content_estimate_mb", "level_estimate_mb", "memory_budget_mb")},
    }


# Blueprints that earn a milestone of their own when the catalog keeps one of their modules but the genre plan
# has none (a VR game with NPCs still needs navigation, audio and UI).
OWN_MILESTONE = {
    "navigation-ai-and-crowds": ("Navigation + AI", "Navigation and agent behaviour for the slice's agent counts.",
                                 ["navigation data build", "agent steering/avoidance", "crowd benchmark"], True),
    "animation-2d-and-3d": ("Animation", "Character animation per ADR.",
                            ["animation runtime per ADR", "skinning/flipbook golden tests"], False),
    "audio-and-spatial-dsp": ("Audio", "Audio graph, mixing and spatialization for the slice.",
                              ["audio graph per ADR", "offline render test of the mix"], False),
    "ui-text-and-hud": ("UI + HUD", "Text rendering and the slice HUD.",
                        ["text renderer per ADR", "HUD golden images"], False),
}
# Blueprints whose kept modules are built inside an existing milestone instead (renderer core lives with the
# Rendering milestone; math with the first milestone that uses it).
HOST_MILESTONE = {"frame-graph-and-gpu-driven": "Rendering", "math-physics-and-determinism": "World"}


def reconcile_kept_blueprints(plan: list, pruning: dict, base: list, replay: list, dim: str, assets: list) -> list:
    """Give every kept catalog module a milestone: its own (OWN_MILESTONE) or a host milestone (HOST_MILESTONE)."""
    cat = load_catalog()
    bp_of = {m["id"]: pruning["built_by"].get(m["id"], m["blueprint"]) for m in cat["modules"]}
    covered = {b for entry in plan for b in entry[2]} | {"verification-profiling-and-ci",
                                                         "gameplay-scripting-and-editor"}
    missing = sorted({bp_of[k] for k in pruning["kept"]} - covered)
    plan = [list(e) for e in plan]
    for bp in missing:
        if bp in OWN_MILESTONE:
            title, goal, deliv, det_gate = OWN_MILESTONE[bp]
            caps = []
            if bp == "animation-2d-and-3d" and dim != "2d" and "skeletal_anim_3d" in assets:
                caps = ["skeletal_anim_3d"]
            if bp == "audio-and-spatial-dsp" and "audio_sfx" in assets:
                caps = ["audio_sfx"]
            gates = base + (replay if det_gate else []) + (["visual"] if bp in ("animation-2d-and-3d",
                                                                                 "ui-text-and-hud") else [])
            plan.append([title, goal, [bp], gates, deliv + ["added because the catalog keeps this module"], caps,
                         "engine-builder"])
            continue
        host = next((e for e in plan if e[0] == HOST_MILESTONE.get(bp)), None) or next(
            (e for e in plan if e[6] == "engine-builder" and e[2]), None)
        if host is not None:
            host[2] = host[2] + [bp]
            host[4] = host[4] + [f"{bp}: only the kept catalog modules ({', '.join(k for k in pruning['kept'] if bp_of[k] == bp)}) at the tier default"]
    return [tuple(e) for e in plan]


def generate_milestones(profile: dict, genre: dict, prompt: str, brownfield: bool = False,
                        check_cmd: str = "python3 scripts/verify.py", dod: dict | None = None,
                        pruning: dict | None = None) -> list:
    xr = profile["xr_mode"] != "none"
    det = profile["determinism"] != "none"
    dim, tier = profile["dimensionality"], profile["scale_tier"]
    low = prompt.lower()
    assets = profile["vertical_slice"]["assets_required"]
    base = BASE_GATES + (["ratchet"] if brownfield else [])
    replay = ["replay"] if det else []
    verify_script = check_cmd.split()[-1] if check_cmd.split() else "scripts/verify.py"
    plan = []
    if brownfield:
        plan.append(("Adoption harness", "Wrap the existing build in the gate runner and freeze a measured ratchet "
                     "baseline before any engine change.", [], ["configure", "build", "unit", "ratchet"],
                     ["characterization tests for every behaviour the next milestones touch",
                      f"{verify_script} wrapping the host build and test commands",
                      f"measured ratchet baseline via {verify_script} --bless ratchet"], [], "engine-architect"))
    else:
        plan.append(("Walking skeleton", "Compiled M0 skeleton: all five layers linked, headless app, CPU reference "
                     "renderer, replay hash and golden image passing every M0 gate.", [],
                     ["configure", "build", "unit", "sanitizers", "replay", "asset_lint", "visual"] +
                     (["xr_stereo"] if xr else []),
                     ["engine_pal, engine_core, engine_systems, engine_world and engine_app targets build with "
                      "warnings as errors", "headless engine_app with --frames/--seed/--print-hash/--capture",
                      "golden image and replay hash blessed", "scripts/verify.py passes every M0 gate"], [],
                     "engine-architect"))
    plan.append(("Platform + HAL bring-up", "Real GPU backend behind the HAL seam, validated headless on a "
                 "software rasterizer with sync validation.", ["hal-rhi-and-shaders", "verification-profiling-and-ci"],
                 base + ["gpu_validation"],
                 ["GPU backend selected per ADR behind the engine_systems seam",
                  "shader compile step producing the backend bytecode",
                  "gpu_validation gate green on the software rasterizer"], [], "engine-builder"))
    threaded = not pruning or "jobs-and-threading" in pruning["kept_blueprints"]
    plan.append(("Core runtime", "Allocators, assertion tiers" + (", job system and threading rules" if threaded else
                                                                  "; single-threaded frame loop (jobs crossed off)")
                 + " in engine_core.", ["core-memory-and-cpp23", "jobs-and-threading"], base + ["tsan"],
                 ["frame/persistent/scratch allocators with tagged accounting",
                  "job system with tests under TSAN" if threaded else
                  "single-threaded frame loop; the job seam stays unimplemented until an extend adds jobs",
                  "zero hot-path allocations proven by a counting test"], [], "engine-builder"))
    residency = profile["performance"].get("content_residency", "resident")
    world_goal = "World storage, fixed-step simulation and render extraction" + (
        " with 64-bit large-world coordinates" if profile["world_scale"] == LWC else "") + {
        "resident": "; all content loaded once at startup",
        "per_level": "; per-level load and unload",
        "streamed": "; cell streaming within per-frame I/O budgets"}[residency]
    world_deliv = ["entity storage per ADR with deterministic iteration order", "fixed-step loop + extraction",
                   "state hash over the world for replay"]
    if residency == "per_level":
        world_deliv.append("level load/unload with a test that the resident set after unload equals the "
                           "pre-load set")
    elif residency == "streamed":
        world_deliv.append("cell streaming with a per-frame I/O budget and a test that a late cell shows a lower "
                           "LOD instead of stalling the frame")
    plan.append(("World", world_goal + ".", ["world-ecs-and-lwc"], base + replay, world_deliv, [],
                 "engine-builder"))
    plan.append(("Input" + (" + XR" if xr else ""), "Action-mapped input, haptics" + (
        ", OpenXR session with late-latched poses" if xr else "") + " and recorded input scripts.",
                 ["input-haptics-and-xr"], base + (["xr_stereo"] if xr else []) + replay,
                 ["action map + recorded input scripts", "gamepad haptics seam"] +
                 (["OpenXR session + NullXR stereo path"] if xr else []), [], "engine-builder"))
    render_bps = ["rendering-2d-and-3d"] + (["frame-graph-and-gpu-driven"] if dim != "2d" and tier != "tier1_indie" else [])
    plan.append(("Rendering", "Genre renderer features on the HAL" + (" with the frame graph" if len(render_bps) > 1
                                                                       else "") + ".",
                 render_bps, base + ["visual", "gpu_validation"],
                 ["renderer path chosen by ADR", "golden-image tests for every new pass",
                  "zero GPU validation errors"], [], "engine-builder"))
    plan.append(("Content pipeline", "Provider-backed asset requests, lint and cook into the DDC.",
                 ["assets-providers-and-cooker"], base + ["asset_lint"],
                 ["asset request briefs for every vertical-slice asset", "asset_lint clean on assets/raw",
                  "cooker writing BLAKE3-keyed cooked blobs"], assets, "engine-builder"))
    if genre["id"] not in ("puzzle_casual", "2d_arcade"):
        plan.append(("Physics + math", "Math library, collision and simulation" + (
            " with the determinism contract" if det else "") + ".", ["math-physics-and-determinism"],
                     base + replay, ["math library with degenerate-input tests", "physics integration per ADR",
                                     "replay hash stable across runs" if det else "simulation stepping tests"], [],
                     "engine-builder"))
    bps = genre["blueprints"]
    wants_net = genre["net"] not in ("none", "optional") or bool(re.search(MULTIPLAYER_RE, low))
    if wants_net:
        plan.append(("Networking", "Netcode model per ADR with a simulated-link test harness.",
                     [NET], base + replay + ["tsan"],
                     ["transport + session layer", "netcode model per ADR", "simulated lossy-link tests"], [],
                     "engine-builder"))
    if genre["id"] in ("3d_rts_mass_units", "2_5d_isometric_arpg", "3d_open_world_rpg") or re.search(
            r"pathfind|navigation|navmesh", low):
        plan.append(("Navigation + AI", "Navigation and agent behaviour for the slice's agent counts.", [NAV],
                     base + replay, ["navigation data build", "agent steering/avoidance", "crowd benchmark"], [],
                     "engine-builder"))
    if ANI in bps or (genre["characters"] and genre["id"] not in ("2d_bullet_hell_roguelike",)) or "character" in low:
        if genre["id"] not in ("racing_sim", "puzzle_casual", "vr_physics_action"):
            plan.append(("Animation", "Character animation per ADR.", [ANI], base + ["visual"],
                         ["animation runtime per ADR", "skinning/flipbook golden tests"],
                         ["skeletal_anim_3d"] if dim != "2d" and "skeletal_anim_3d" in assets else [], "engine-builder"))
    if AUD in bps:
        plan.append(("Audio", "Audio graph, mixing and spatialization for the slice.", [AUD], base,
                     ["audio graph per ADR", "offline render test of the mix"],
                     ["audio_sfx"] if "audio_sfx" in assets else [], "engine-builder"))
    if UI in bps:
        plan.append(("UI + HUD", "Text rendering and the slice HUD.", [UI], base + ["visual"],
                     ["text renderer per ADR", "HUD golden images"], [], "engine-builder"))
    if tier == "tier3_aaa" or re.search(r"\beditor\b", low):
        plan.append(("Gameplay + editor", "Gameplay layer and editor seam per ADR.", [ED], base,
                     ["gameplay module boundary", "editor seam per ADR"], [], "engine-builder"))
    if pruning:
        # The catalog decides what is built: a blueprint with no kept module is void in its milestone, and a
        # milestone whose blueprints are all void is not generated at all (Pac-Man gets no job system milestone).
        kept_bps, pruned = set(pruning["kept_blueprints"]), []
        for title, goal, bp, gates, deliv, caps, owner in plan:
            if bp and owner == "engine-builder":
                bp = [b for b in bp if b in kept_bps]
                if not bp:
                    continue
            pruned.append((title, goal, bp, gates, deliv, caps, owner))
        plan = reconcile_kept_blueprints(pruned, pruning, base, replay, dim, assets)
    milestones, prev = [], None
    for idx, (title, goal, bp, gates, deliv, caps, owner) in enumerate(plan):
        mid = f"M{idx}"
        if dod and dod.get("heading"):
            deliv = deliv + [f"host Definition of Done satisfied ({dod['file']}: {dod['heading']})"]
        milestones.append(_milestone(mid, title, goal, bp, gates, deliv, [prev] if prev else [], caps, owner, check_cmd,
                                     profile))
        prev = mid
    final_gates = set(g for m in milestones for g in m["gates"]) | {"perf"} | ({"ratchet"} if brownfield else set())
    deliv = ["vertical slice scenario runs headless end to end",
             "every vertical-slice acceptance criterion measured in the evidence",
             "perf gate: p99 frame time within the profile budget"]
    if dod and dod.get("heading"):
        deliv.append(f"host Definition of Done satisfied ({dod['file']}: {dod['heading']})")
    milestones.append(_milestone("M_FINAL", "Genre vertical slice",
                                 f"{profile['vertical_slice']['name']}: {profile['vertical_slice']['description']}",
                                 ["verification-profiling-and-ci", "gameplay-scripting-and-editor"], final_gates, deliv,
                                 [m["id"] for m in milestones], assets, "engine-builder", check_cmd, profile))
    return milestones


# Content working set per genre: (largest level/area MB, level count). Rough shipped-content assumptions, not
# measurements: the pruning ADR records them and engine-builder re-checks them against cooked asset sizes.
GENRE_CONTENT = {
    "2d_arcade": (4, 1), "puzzle_casual": (40, 1), "2d_bullet_hell_roguelike": (200, 1),
    "2d_rollback_fighter": (150, 12), "2d_platformer": (40, 40), "2_5d_isometric_arpg": (600, 10),
    "3d_rts_mass_units": (800, 20), "3d_competitive_shooter": (1200, 10), "3d_open_world_rpg": (6000, 20),
    "3d_action_adventure": (1000, 15), "vr_physics_action": (500, 10), "racing_sim": (900, 20),
    "mmo_online_world": (8000, 30),
}
LEVEL_WORDS = r"levels?|stages?|maps?|tracks?|chapters?|worlds?|arenas?|missions?|zones?"


def content_residency(genre_id: str, low: str, world: str, memory_mb: int) -> tuple:
    """(level_mb, total_mb, residency, note). Residency follows the memory budget, not the genre label:
    resident when all content fits half the budget, per_level when the largest level does, else streamed."""
    level_mb, levels = GENRE_CONTENT[genre_id]
    counts = [int(n) for n in re.findall(r"(\d{1,4})\s+(?:" + LEVEL_WORDS + r")\b", low)]
    if counts:
        levels = max(1, max(counts))
    elif re.search(r"single[- ]screen|one[- ]screen|single (?:level|stage|map)|one (?:level|stage|map)", low):
        levels = 1
    if re.search(r"\b4k textures|hand-painted 4k|photoreal", low):
        level_mb *= 4
    total = level_mb * levels
    half = memory_mb // 2
    if world == LWC or re.search(r"open world|open-world|seamless", low):
        residency = "streamed"
    elif total <= half:
        residency = "resident"
    elif level_mb <= half:
        residency = "per_level"
    else:
        residency = "streamed"
    note = (f"content assumption: {levels} level(s) x ~{level_mb} MB = ~{total} MB against half the "
            f"{memory_mb} MB budget -> {residency}")
    return level_mb, total, residency, note


def infer_profile(prompt: str, genre_id=None, team_size=None, months=None, platforms=None, mode="autonomous",
                  name="Engine", adr_start: int = 1, origin="greenfield", host_caps: dict | None = None,
                  host_config: dict | None = None) -> dict:
    if not prompt or not prompt.strip():
        raise CtlError("--prompt must not be empty")
    if genre_id:
        if genre_id not in GENRE_BY_ID:
            raise CtlError(f"unknown --genre {genre_id!r}; valid: {', '.join(GENRE_BY_ID)}")
        genre_note = f"genre forced by --genre {genre_id}"
    else:
        genre_id, genre_note = detect_genre(prompt)
    genre = GENRE_BY_ID[genre_id]
    low = prompt.lower()
    tier = genre["tier"]
    if re.search(r"(?<![a-z0-9])aaa(?![a-z0-9])", low):
        tier = "tier3_aaa"
    elif re.search(r"(?<![a-z0-9])aa(?![a-z0-9])", low) and tier == "tier1_indie":
        tier = "tier2_aa"
    determinism = genre["determinism"]
    if re.search(r"lockstep|cross-platform determinis", low):
        determinism = "lockstep_cross_platform"
    elif determinism == "none" and re.search(r"determinis|replay", low):
        determinism = "replay_same_binary"
    world = genre["world_scale"]
    km = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*(?:km|kilomet)(?!2|²)", low)]
    km2 = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*(?:km2|km²|square kilomet)", low)]
    if re.search(r"open world|open-world|planet|space sim|large world|seamless world", low) or any(
            v >= 10 for v in km) or any(v >= 100 for v in km2):
        world = LWC
    xr_mode, xr_targets = detect_xr(prompt, genre_id)
    fps = genre["fps"]
    prompt_fps, prompt_tick = parse_rates(low)
    host_perf = host_performance(host_config)
    rate_notes = []
    if prompt_fps is not None:
        fps = max(30, min(240, prompt_fps))
    elif "fps" in host_perf:
        fps = max(30, min(240, host_perf["fps"]))
        rate_notes.append(f"target_fps {fps} from host config performance (genre default {genre['fps']})")
    if xr_mode != "none" and prompt_fps is None:
        fps = max(fps, 90)
    tick = genre["tick"]
    if prompt_tick is not None:
        tick = max(10, min(240, prompt_tick))
    if xr_mode != "none" and genre_id == "vr_physics_action":
        tick = max(tick, fps)
    team, span = parse_team_months(prompt, team_size, months)
    features = {k for k, pat in FEATURE_PATTERNS.items() if re.search(pat, low)}
    host_plats = map_host_platforms((host_config or {}).get("platforms"))
    if host_plats and not platforms:
        rate_notes.append(f"base platforms from host config: {', '.join(host_plats)}")
    plats = platforms if platforms else detect_platforms(prompt, xr_targets, host_plats or None)
    bad = [p for p in plats if p not in PLATFORMS]
    if bad:
        raise CtlError(f"unknown platform(s): {', '.join(bad)}; valid: {', '.join(PLATFORMS)}")
    memory = {"tier1_indie": 1024, "tier2_aa": 4096, "tier3_aaa": 8192}[tier]
    if any(p in plats for p in ("standalone_xr_android", "android_arm64", "ios_arm64", "switch2")):
        memory = min(memory, 2048)
    if "memory" in host_perf:
        memory = host_perf["memory"]
        rate_notes.append(f"memory_budget_mb {memory} from host config performance")
    budget = round(1000.0 / fps, 2)
    backends = ["null", "cpu_reference", "lavapipe"]
    if "windows_x64" in plats:
        backends.append("warp")
    if "macos_arm64" in plats or "ios_arm64" in plats:
        backends.append("metal")
    if xr_mode != "none":
        backends.append("null_xr")
        if host_caps and "monado_headless" in host_caps.get("verification_backends", []):
            backends.append("monado_headless")
    net = genre["net"]
    if net == "optional":
        net = "server_auth_prediction" if re.search(MULTIPLAYER_RE, low) else "none"
    elif net == "none" and re.search(MULTIPLAYER_RE, low):
        net = "server_auth_prediction"
    subsystems = choose_subsystems(genre, tier, genre["dim"], xr_mode, determinism, net)
    for idx, key in enumerate(SUBSYSTEMS):
        subsystems[key]["adr"] = f"ADR-{adr_start + 1 + idx:04d}"
    now = utc_now()
    level_mb, content_mb, residency, content_note = content_residency(genre_id, low, world, memory)
    rate_notes.append(content_note)
    scope = scope_assessment(tier, genre_id, team, span, features)
    scope["rationale"].insert(0, genre_note)
    scope["rationale"].extend(rate_notes)
    profile = {
        "schema_version": 1, "engine_name": name, "origin": origin, "mode": mode, "prompt": prompt.strip(),
        "genre": genre_id, "scale_tier": tier, "dimensionality": genre["dim"], "world_scale": world,
        "xr_mode": xr_mode, "xr_targets": xr_targets, "target_platforms": plats,
        "verification_backends": ordered(backends, BACKENDS),
        "performance": {"target_fps": fps, "frame_budget_ms": budget, "sim_tick_hz": tick,
                        "max_input_latency_ms": genre["latency_ms"], "memory_budget_mb": memory,
                        "content_estimate_mb": content_mb, "level_estimate_mb": level_mb,
                        "content_residency": residency},
        "determinism": determinism, "subsystems": subsystems,
        "vertical_slice": vertical_slice(genre_id, budget, tick, fps),
        "scope_assessment": scope, "created_utc": now, "updated_utc": now,
    }
    return profile


def infer_all(prompt, genre_id=None, team_size=None, months=None, platforms=None, mode="autonomous", name="Engine",
              adr_start=1, origin="greenfield", host_caps=None, check_cmd="python3 scripts/verify.py", dod=None,
              host_config=None, no_skeleton=False):
    profile = infer_profile(prompt, genre_id, team_size, months, platforms, mode, name, adr_start, origin, host_caps,
                            host_config)
    pruning = prune_profile(profile, no_skeleton=no_skeleton)
    milestones = generate_milestones(profile, GENRE_BY_ID[profile["genre"]], prompt, origin == "brownfield",
                                     check_cmd, dod, pruning)
    return profile, {"schema_version": 1, "engine_name": name, "milestones": milestones}


# ----------------------------------------------------------------------------------------------
# ADRs (host directory + numbering honoured; append-only, superseded never edited beyond Status)
# ----------------------------------------------------------------------------------------------

ADR_FILE_RE = re.compile(r"(?i)^(?:adr[-_]?)?(\d{3,5})(?=[-_. ]|$)")
SUBSYSTEM_INFO = {
    "platform_layer": ("Platform layer", "one library covers window, input, gamepad haptics and audio device",
                       "console PALs remain separate native work", [("GLFW", "window+input only; a second library "
                                                                     "is always needed for audio/haptics")]),
    "gpu_api": ("GPU abstraction", "the GPU seam matches the tier's need for barrier/bindless control",
                "an own HAL is multi-backend work; SDL_GPU hides barriers and async queues",
                [("bgfx", "mature, but hides barriers/bindless/async queues that tier2/3 need to own")]),
    "shader_pipeline": ("Shader pipeline", "one shader source of truth produces every backend bytecode",
                        "compiler version drift must be pinned and probed at build time",
                        [("GLSL as source of truth", "no DXIL path, weakest module story")]),
    "ecs": ("World storage / ECS", "cache-friendly iteration and deterministic ordering for replay",
            "query and change-detection rules every system must follow",
            [("OOP GameObject hierarchy", "fights cache, parallelism and change detection")]),
    "physics": ("Physics", "proven solver behind the engine's own collision seam",
                "determinism scope must be stated per ADR (same binary vs cross-platform)",
                [("PhysX 5", "GPU features do not help determinism or CPU-only CI"),
                 ("Bullet", "low maintenance velocity")]),
    "navigation": ("Navigation", "navigation matched to the slice's agent counts",
                   "navigation data must be rebuilt when level geometry changes",
                   [("hand-rolled 3D navmesh builder", "years of edge cases an existing library already solved")]),
    "animation": ("Animation", "animation runtime sized to the tier", "tier3 techniques stay capability-gated",
                  [("motion matching everywhere", "tier3-only; data and tooling cost dominate below tier3")]),
    "audio": ("Audio", "small, dependency-light audio core with a DSP seam", "advanced propagation is later work",
              [("middleware at M0", "licence and CI friction before the engine needs it")]),
    "ui": ("UI, text and HUD", "crisp scalable text and a HUD contract separate from dev UI",
           "font atlas generation becomes a cook step",
           [("shipping HUD in Dear ImGui", "no focus navigation, DPI or HDR paper-white contract")]),
    "networking": ("Networking", "netcode model matched to the genre", "determinism or authority rules constrain "
                   "gameplay code", [("generic replication framework first", "the genre model decides bandwidth, "
                                      "latency hiding and cheat surface")]),
    "scripting": ("Gameplay and editor", "iteration speed matched to the team size",
                  "editor and hot-reload seams need their own tests",
                  [("agentic editor hooks as a requirement", "dogma, not a measured need")]),
    "asset_pipeline": ("Asset pipeline", "open interchange formats in, BLAKE3-keyed cooked blobs out",
                       "cook times grow with content; the DDC cache must be shared",
                       [("Assimp at runtime", "heavy, non-deterministic import surface (allowed offline only)"),
                        ("DDS-only pipeline", "no ASTC/mobile path, no supercompression")]),
    "package_manager": ("Build and packages", "reproducible dependency graph pinned by a baseline",
                        "first configure downloads and builds dependencies",
                        [("Conan 2", "solid, but a second CMake integration model")]),
    "test_framework": ("Test framework", "hermetic first build with zero external test dependencies",
                       "the harness covers fewer matchers than a full framework",
                       [("GoogleTest as unconditional default", "breaks the hermetic first build")]),
}
SUBSYSTEM_GATES = {
    "platform_layer": "configure, build, unit", "gpu_api": "gpu_validation, visual",
    "shader_pipeline": "build, gpu_validation", "ecs": "unit, replay, perf", "physics": "unit, replay",
    "navigation": "unit, perf", "animation": "visual, unit", "audio": "unit", "ui": "visual",
    "networking": "unit, replay, tsan", "scripting": "unit", "asset_pipeline": "asset_lint",
    "package_manager": "configure, build", "test_framework": "unit, sanitizers",
}
SUBSYSTEM_LADDER_BP = {"gpu_api": "hal-rhi-and-shaders", "ecs": "world-ecs-and-lwc",
                       "physics": "math-physics-and-determinism", "navigation": "navigation-ai-and-crowds",
                       "animation": "animation-2d-and-3d", "audio": "audio-and-spatial-dsp", "ui": "ui-text-and-hud",
                       "networking": "networking-and-multiplayer", "scripting": "gameplay-scripting-and-editor",
                       "asset_pipeline": "assets-providers-and-cooker"}
PLATFORM_NOTES = {
    "windows_x64": "D3D12 + Vulkan; WARP for headless validation", "linux_x64": "Vulkan; lavapipe for headless CI",
    "linux_arm64": "Vulkan", "macos_arm64": "Metal 3 (Apple Silicon)", "ios_arm64": "Metal 3",
    "android_arm64": "Vulkan; probe device capabilities at build time", "standalone_xr_android":
    "OpenXR on Android; Vulkan multiview", "ps5": "native PAL + console SDK under NDA",
    "xbox_series": "native PAL + GDK under NDA", "switch2": "native PAL + console SDK under NDA",
    "web_wasm": "WebGPU path not covered by this ADR; probe at build time",
}


def adr_files(adr_dir: Path) -> dict:
    out = {}
    if adr_dir.is_dir():
        for path in sorted(adr_dir.glob("*.md")):
            match = ADR_FILE_RE.match(path.name)
            if match:
                out.setdefault(int(match.group(1)), path)
    return out


def next_adr_number(*dirs: Path) -> int:
    nums = [n for d in dirs for n in adr_files(d)]
    return (max(nums) + 1) if nums else 1


def adr_filename(adr_dir: Path, num: int, slug: str) -> str:
    names = [p.name for p in adr_files(adr_dir).values()]
    numeric_style = bool(names) and all(not n.lower().startswith("adr") for n in names)
    return f"{num:04d}-{slug}.md" if numeric_style else f"ADR-{num:04d}-{slug}.md"


def find_adr(root: Path, adr_id: str, conv: dict | None = None):
    match = re.fullmatch(r"ADR-(\d{4})", adr_id or "")
    if not match:
        return None
    num = int(match.group(1))
    dirs = []
    if conv:
        dirs.append(root / conv["config"]["adr_dir"])
    dirs.append(root / ".engine" / "adr")
    for d in dirs:
        hit = adr_files(d).get(num)
        if hit:
            return hit
    return None


def mark_superseded(path: Path, new_id: str) -> bool:
    """The only permitted edit of an existing ADR: its Status line becomes 'Superseded by ADR-NNNN'."""
    lines = (read_text(path) or "").splitlines(keepends=True)
    for i, line in enumerate(lines):
        inline = re.match(r"^(\s*[-*]?\s*\**Status\**\s*:\**\s*)(.*?)(\r?\n?)$", line, re.I)
        if inline:
            lines[i] = f"{inline.group(1)}Superseded by {new_id}{inline.group(3)}"
            path.write_text("".join(lines), encoding="utf-8")
            return True
        if re.match(r"^\s*#{1,6}\s*Status\s*$", line, re.I):
            for j in range(i + 1, len(lines)):
                if lines[j].strip():
                    if lines[j].lstrip().startswith("#"):
                        break
                    ending = "\n" if lines[j].endswith("\n") else ""
                    lines[j] = f"Superseded by {new_id}{ending}"
                    path.write_text("".join(lines), encoding="utf-8")
                    return True
            break
    return False


def render_template(name: str, mapping: dict) -> str:
    text = read_text(TEMPLATE_DIR / name)
    if text is None:
        raise CtlError(f"template missing: {TEMPLATE_DIR / name}")
    left = sorted(set(re.findall(r"\{\{([A-Z0-9_]+)\}\}", text)) - set(mapping))
    if left:
        raise CtlError(f"template {name} has unfilled variables: {', '.join(left)}")
    # One pass over the template only: substituted values (prompt text) are never re-scanned for variables.
    return re.sub(r"\{\{([A-Z0-9_]+)\}\}", lambda m: str(mapping[m.group(1)]), text)


def _bullets(items) -> str:
    return "\n".join(f"- {i}" for i in items) if items else "- none recorded"


def perf_rows(profile: dict | None) -> str:
    if not profile:
        return "| frame time p99 | per profile.json | not measured | perf | `build/perf.json` |"
    p = profile["performance"]
    rows = [("frame time p99", f"<= {p['frame_budget_ms']} ms (1000 / {p['target_fps']} fps)", "perf"),
            ("simulation tick", f"{p['sim_tick_hz']} Hz fixed step", "replay"),
            ("input latency", f"<= {p['max_input_latency_ms']} ms", "perf"),
            ("memory", f"<= {p['memory_budget_mb']} MB", "perf"),
            ("hot-path allocations", "0 per frame", "unit")]
    return "\n".join(f"| {m} | {b} | not measured yet | {g} | `build/perf.json` |" for m, b, g in rows)


def platform_rows(profile: dict | None) -> str:
    plats = profile["target_platforms"] if profile else ["windows_x64", "linux_x64"]
    return "\n".join(f"| {p} | yes | {PLATFORM_NOTES[p]} |" for p in plats)


def ladder_text(ladder, current: int = 0) -> str:
    if not ladder:
        return "- rung 0: this decision\n- rung 1: none; an escalation blocks the milestone and hands it to co_architect mode"
    out = []
    for i, rung in enumerate(ladder):
        mark = " (this decision)" if i == current else (" (above this decision)" if i < current else "")
        out.append(f"- rung {i}: {rung}{mark}")
    out.append(f"- rung {len(ladder)}: none; an escalation below rung {len(ladder) - 1} blocks the milestone and "
               f"hands it to co_architect mode")
    return "\n".join(out)


def build_adr(adr_id, title, status, context, decision, positive=(), negative=(), neutral=(), ladder=None,
              rung=0, profile=None, verification="", alternatives=(), supersedes=None) -> str:
    alt = "\n\n".join(f"### {name}\n\n{why}" for name, why in alternatives) if alternatives else \
        "### Status quo\n\nRejected: the decision above is required by the milestone loop."
    return render_template("adr-template.md", {
        "ADR_ID": adr_id, "TITLE": title, "STATUS": status, "DATE": utc_now()[:10],
        "SUPERSEDES": supersedes or "none", "CONTEXT": context, "DECISION": decision,
        "CONSEQUENCES_POSITIVE": _bullets(positive), "CONSEQUENCES_NEGATIVE": _bullets(negative),
        "CONSEQUENCES_NEUTRAL": _bullets(neutral), "FALLBACK_LADDER": ladder_text(ladder or [], rung),
        "PERFORMANCE_ROWS": perf_rows(profile), "PLATFORM_ROWS": platform_rows(profile),
        "VERIFICATION": verification or "`scripts/verify.py` gates of the milestone that implements this decision.",
        "ALTERNATIVES": alt})


def write_adr(root: Path, conv: dict, slug: str, title: str, body_fn, reuse_if=None, supersede=None) -> dict:
    """Allocate the next free number in the host ADR dir and write the ADR.

    reuse_if: text that, when found in an existing ADR with the same slug, makes that ADR reused unchanged.
    When an ADR with the same slug exists but does not contain reuse_if, the new ADR supersedes it.
    """
    adr_dir = root / conv["config"]["adr_dir"]
    adr_dir.mkdir(parents=True, exist_ok=True)
    existing = [(n, p) for n, p in adr_files(adr_dir).items() if p.name.lower().endswith(f"-{slug}.md")]
    if existing:
        num, path = existing[-1]
        if reuse_if is not None and reuse_if in (read_text(path) or ""):
            return {"id": f"ADR-{num:04d}", "path": rel(path, root), "reused": True}
        supersede = supersede or f"ADR-{num:04d}"
    num = next_adr_number(adr_dir, root / ".engine" / "adr")
    adr_id = f"ADR-{num:04d}"
    path = adr_dir / adr_filename(adr_dir, num, slug)
    path.write_text(body_fn(adr_id, supersede), encoding="utf-8")
    superseded = None
    if supersede:
        old = find_adr(root, supersede, conv)
        if old and old != path and mark_superseded(old, adr_id):
            superseded = supersede
    return {"id": adr_id, "path": rel(path, root), "reused": False, "superseded": superseded}


def subsystem_adr_body(profile: dict, key: str):
    title, pos, neg, alts = SUBSYSTEM_INFO[key]
    choice = profile["subsystems"][key]
    ladder, rung = subsystem_ladder(profile, key)

    def body(adr_id, supersedes):
        return build_adr(
            adr_id, f"{title}: {choice['choice']}", "Accepted",
            f"Genre `{profile['genre']}` at `{profile['scale_tier']}` ({profile['dimensionality']}), "
            f"determinism `{profile['determinism']}`, world scale `{profile['world_scale']}`, XR `{profile['xr_mode']}`. "
            f"Prompt: \"{profile['prompt']}\".",
            f"Use **{choice['choice']}** for the {title.lower()} subsystem. Fallback: {choice['fallback']}.",
            [pos], [neg], [f"recorded in `.engine/profile.json` subsystems.{key}"], ladder, rung, profile,
            f"Gates that prove this decision: {SUBSYSTEM_GATES[key]} (run by `scripts/verify.py`).", alts, supersedes)
    return body, choice["choice"]


def contract_adr_body(profile: dict, conv: dict):
    def body(adr_id, supersedes):
        return build_adr(
            adr_id, "Adopt the .engine contract and milestone loop", "Accepted",
            "The engine is built by agents across many sessions. State must survive sessions, every unit of work "
            "must be verified headless, and failures must roll back instead of accumulating.",
            "Keep `.engine/profile.json`, `.engine/milestones.json` (M0..M_FINAL), host capabilities, host "
            "conventions and content providers as machine-validated JSON. One milestone per sprint; a milestone "
            f"is done only when `scripts/verify.py` passes its gates. ADRs live in `{conv['config']['adr_dir']}`.",
            ["sessions resume from files, not memory", "every milestone has a headless pass/fail command"],
            ["process overhead per milestone", "schema changes need both CLIs updated"],
            ["host process rules (write/commit approval, ADR location) win over skill defaults"],
            ["three attempts per milestone, then escalate one fallback rung with a superseding ADR",
             "ladder exhausted: milestone blocked, co_architect mode"], 0, profile,
            "`python3 scripts/verify.py --milestone M0` and `architect_ctl.py validate`.",
            [("Free-form task list", "no machine-checkable done state, no rollback discipline")], supersedes)
    return body


# ----------------------------------------------------------------------------------------------
# progress log and skeleton copy
# ----------------------------------------------------------------------------------------------

def append_progress(root: Path, engine_name: str, milestone: str, event: str, details) -> None:
    path = root / ".engine" / "progress.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    detail_text = _bullets(details)
    if not path.exists():
        path.write_text(render_template("progress-template.md", {
            "ENGINE_NAME": engine_name, "UTC": utc_now(), "SKILL": "engine-architect", "MILESTONE": milestone,
            "EVENT": event, "DETAILS": detail_text}), encoding="utf-8")
        return
    with path.open("a", encoding="utf-8") as fh:
        fh.write(f"\n## {utc_now()} engine-architect {milestone} {event}\n\n{detail_text}\n")


def skeleton_dir() -> Path:
    override = os.environ.get("ARCHITECT_CTL_SKELETON_DIR")
    return Path(override) if override else SKELETON_DIR


def _substitute(data: bytes, name: str):
    if b"\0" in data:
        return data
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    return text.replace("__ENGINE_NAME__", name).replace("__ENGINE_SLUG__", engine_slug(name)).encode("utf-8")


def copy_skeleton(root: Path, name: str, force: bool, only=None, dest_map=None) -> dict:
    src_root = skeleton_dir()
    result = {"available": src_root.is_dir(), "copied": [], "skipped_existing": []}
    if not result["available"]:
        return result
    for src in sorted(src_root.rglob("*")):
        if not src.is_file() or "__pycache__" in src.parts or src.suffix == ".pyc":
            continue
        relp = src.relative_to(src_root).as_posix()
        if only is not None and relp not in only:
            continue
        target_rel = (dest_map or {}).get(relp, relp).replace("__ENGINE_SLUG__", engine_slug(name))
        dst = root / target_rel
        if dst.exists() and not force:
            result["skipped_existing"].append(target_rel)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(_substitute(src.read_bytes(), name))
        shutil.copymode(src, dst)
        result["copied"].append(target_rel)
    return result


# ----------------------------------------------------------------------------------------------
# init
# ----------------------------------------------------------------------------------------------

# Agent frameworks use engine.name for the engine *kind* (Custom, Godot, Unity, Unreal), not the engine's own name.
ENGINE_KIND_WORDS = {"custom", "godot", "unity", "unreal", "unreal engine", "none", "other", "tbd", "unknown"}


def _cmake_project_name(root: Path):
    match = re.search(r"(?im)^\s*project\s*\(\s*([A-Za-z_][A-Za-z0-9_.-]*)", read_text(root / "CMakeLists.txt") or "")
    return match.group(1) if match else None


def _engine_name(args_name, conv, root: Path) -> str:
    configured = conv["config"].get("engine_name")
    if configured and configured.strip().lower() in ENGINE_KIND_WORDS:
        configured = None
    return sanitize_engine_name(args_name or configured or _cmake_project_name(root) or root.name or "Engine")


def compute_discovery(root: Path, host: HostEnv) -> tuple:
    """probe-host, discover-host and discover-providers in memory (nothing written)."""
    caps = probe_host(host, False)
    conv = discover_host(root)
    providers = discover_providers(root, host, conventions=conv)
    return caps, conv, providers


def save_discovery(root: Path, caps: dict, conv: dict, providers: dict) -> None:
    write_json(root / ".engine" / "host-capabilities.json", caps)
    write_json(root / ".engine" / "host-conventions.json", conv)
    write_json(root / ".engine" / "content-providers.json", providers)


def write_discovery(root: Path, host: HostEnv) -> tuple:
    caps, conv, providers = compute_discovery(root, host)
    save_discovery(root, caps, conv, providers)
    return caps, conv, providers


def cmd_init(args, host: HostEnv) -> int:
    root = Path(args.root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    eng = root / ".engine"
    stage2 = False
    if (eng / "profile.json").exists() and not args.force:
        try:
            existing = json.loads((eng / "profile.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            existing = {}
        if args.mode == "co_architect" and existing.get("mode") == "co_architect" and not (
                eng / "milestones.json").exists():
            stage2 = True
        else:
            raise CtlError(".engine/profile.json already exists; re-run with --force to re-initialise", EXIT_USAGE)
    # Infer before writing anything: a bad prompt, genre or platform list leaves the repository untouched.
    caps, conv, providers = compute_discovery(root, host)
    name = _engine_name(args.name, conv, root)
    platforms = split_csv(args.platforms) or None
    adr_dir = root / conv["config"]["adr_dir"]
    profile, ms = infer_all(args.prompt, args.genre, args.team_size, args.months, platforms, args.mode, name,
                            next_adr_number(adr_dir, eng / "adr"), "greenfield", caps,
                            dod=conv["definition_of_done"], host_config=conv["config"],
                            no_skeleton=bool(getattr(args, "no_skeleton", False)))
    verdict = profile["scope_assessment"]["verdict"]
    if args.mode == "autonomous" and verdict != "proceed" and not getattr(args, "accept_scope_risk", False):
        # Pushback is mechanical: autonomous mode never scaffolds a plan its own scope check rejects.
        raise CtlError(f"scope verdict {verdict}: nothing written. Re-run with --mode co_architect (the human picks "
                       f"reduce / existing engine / proceed-as-risk), or --accept-scope-risk when the human already "
                       f"accepted it", EXIT_ESCALATE,
                       {"scope_verdict": verdict, "rationale": profile["scope_assessment"]["rationale"]})
    save_discovery(root, caps, conv, providers)
    warnings = []
    if verdict != "proceed":
        warnings.append(f"scope verdict {verdict}: " + "; ".join(profile["scope_assessment"]["rationale"][1:]))
    if conv["config"].get("code_root") and conv["config"]["code_root"].strip("/") != "engine":
        warnings.append(f"host code_root is {conv['config']['code_root']!r}; the skeleton uses engine/<module>/ "
                        f"and game/src/ — record any remap in an ADR")
    summary = {"command": "init", "root": str(root), "engine_name": name, "mode": args.mode,
               "genre": profile["genre"], "scale_tier": profile["scale_tier"], "xr_mode": profile["xr_mode"],
               "scope_verdict": verdict,
               "policies": {"write_policy": conv["policies"]["write_policy"],
                            "commit_policy": conv["policies"]["commit_policy"]},
               "adr_dir": conv["config"]["adr_dir"], "warnings": warnings}
    if args.mode == "co_architect" and not stage2:
        errs = schema_errors("profile", profile)
        if errs:
            raise CtlError("inferred profile failed schema validation", EXIT_FAIL, {"errors": errs})
        write_json(eng / "profile.json", profile)
        append_progress(root, name, "M0", "co_architect-gate", [
            f"profile drafted: {profile['genre']} / {profile['scale_tier']} / verdict {verdict}",
            "waiting for the human to answer the gate questions; skeleton not copied"])
        summary.update(stage="gate_questions", gate_questions_source="none: the agent asks the human",
                       next="answer the gate questions, then re-run init --mode co_architect with the confirmed "
                            "flags (no --force needed while milestones.json is absent)")
        print(dumps(summary), end="")
        return EXIT_OK
    adrs = [write_adr(root, conv, "adopt-the-engine-contract-and-milestone-loop",
                      "Adopt the .engine contract and milestone loop", contract_adr_body(profile, conv),
                      reuse_if="Adopt the .engine contract and milestone loop")]
    for key in SUBSYSTEMS:
        body, choice = subsystem_adr_body(profile, key)
        info = write_adr(root, conv, f"subsystem-{key.replace('_', '-')}", key, body, reuse_if=f"**{choice}**")
        profile["subsystems"][key]["adr"] = info["id"]
        adrs.append(info)
    write_json(eng / "profile.json", profile)
    write_json(eng / "milestones.json", ms)
    pruning = prune_profile(profile, no_skeleton=args.no_skeleton)
    write_json(eng / "pruning.json", pruning)
    if pruning["conflicts"]:
        warnings.append("catalog conflicts (resolve by ADR or co_architect): " + "; ".join(pruning["conflicts"]))
    summary["pruning"] = {"kept": len(pruning["kept"]), "seam_only": pruning["seam_only"],
                          "crossed_off": pruning["crossed_off"], "conflicts": pruning["conflicts"]}
    skeleton = {"available": skeleton_dir().is_dir(), "copied": [], "skipped_existing": [], "requested": False}
    if not args.no_skeleton:
        skeleton = copy_skeleton(root, name, args.force)
        skeleton["requested"] = True
        if not skeleton["available"]:
            warnings.append(f"M0 skeleton not found at {skeleton_dir()}; nothing copied")
    append_progress(root, name, "M0", "init", [
        f"genre {profile['genre']}, tier {profile['scale_tier']}, xr {profile['xr_mode']}, verdict {verdict}",
        f"milestones: {', '.join(m['id'] for m in ms['milestones'])}",
        f"ADRs: {', '.join(a['id'] for a in adrs)} in {conv['config']['adr_dir']}",
        f"skeleton files copied: {len(skeleton['copied'])}"])
    errors, val_warnings = validate_root(root)
    summary.update(stage="complete", milestones=[m["id"] for m in ms["milestones"]],
                   adrs=[a["id"] for a in adrs], skeleton={"copied": len(skeleton["copied"]),
                                                          "skipped_existing": skeleton["skipped_existing"],
                                                          "available": skeleton["available"]},
                   providers={r: providers["roles"][r]["bindings"][0]["provider_id"] for r in ROLES},
                   validate={"ok": not errors, "errors": errors, "warnings": val_warnings})
    print(dumps(summary), end="")
    return EXIT_OK if not errors else EXIT_FAIL


# ----------------------------------------------------------------------------------------------
# adopt (brown-field scan; never modifies existing files)
# ----------------------------------------------------------------------------------------------

SRC_EXT = {".h", ".hh", ".hpp", ".hxx", ".inl", ".ipp", ".c", ".cc", ".cpp", ".cxx", ".ixx", ".cppm", ".m", ".mm"}
VENDOR_DIRS = {"third_party", "thirdparty", "3rdparty", "external", "extern", "vendor", "deps"}
PLATFORM_DIRS = {"platform", "pal", "os", "hal", "backends", "third_party", "external", "vendor"}
FINGERPRINTS = [("SDL3/", "sdl3"), ("vulkan/", "vulkan"), ("d3d12.h", "d3d12"), ("Metal/", "metal"),
                ("entt/", "entt"), ("flecs", "flecs"), ("box2d/", "box2d"), ("Jolt/", "jolt"),
                ("imgui.h", "dear_imgui"), ("miniaudio.h", "miniaudio"), ("cgltf.h", "cgltf"),
                ("meshoptimizer.h", "meshoptimizer"), ("ktx.h", "ktx"), ("openxr/", "openxr"), ("tracy/", "tracy"),
                ("gtest/", "googletest"), ("catch2/", "catch2"), ("doctest", "doctest")]
PLATFORM_MACRO_RE = re.compile(
    r"^\s*#\s*(?:if|ifdef|ifndef|elif)\b.*\b(?:_WIN32|_WIN64|__linux__|__APPLE__|__ANDROID__|__EMSCRIPTEN__|"
    r"_MSC_VER|__GNUC__|__clang__|__x86_64__|_M_X64|_M_ARM64|__aarch64__|__unix__|__MINGW32__|__FreeBSD__|"
    r"TARGET_OS_[A-Z_]+)\b")
INCLUDE_RE = re.compile(r"^\s*#\s*include\s*[<\"]([^>\"]+)[>\"]", re.M)
LAYER_RANKS = {"platform": 0, "pal": 0, "os": 0, "hal": 0, "core": 1, "base": 1, "foundation": 1, "common": 1,
               "memory": 1, "math": 1, "jobs": 1, "containers": 1, "input": 2, "renderer": 2, "render": 2,
               "rendering": 2, "rhi": 2, "gfx": 2, "graphics": 2, "audio": 2, "xr": 2, "physics": 2, "net": 2,
               "network": 2, "networking": 2, "ai": 2, "animation": 2, "ui": 2, "assets": 2, "io": 2, "ecs": 3,
               "sim": 3, "world": 3, "scene": 3, "gameplay": 3, "streaming": 3, "game": 4, "app": 4, "editor": 4}
TEST_DIR_NAMES = {"test", "tests", "unittest", "unittests", "unit_tests", "testing"}
STD_PATTERNS = [r"CMAKE_CXX_STANDARD\s+(\d+)", r"cxx_std_(\d+)", r"/std:c\+\+(\w+)", r"-std=(?:c|gnu)\+\+(\w+)",
                r"<LanguageStandard>stdcpp(\w+)</LanguageStandard>", r"cpp_std\s*=\s*c\+\+(\w+)",
                r"cppdialect\s*\"C\+\+(\w+)\""]


def _source_walk(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in WALK_SKIP_DIRS and d.lower() not in VENDOR_DIRS
                             and d not in (".engine", ".claude", ".agents", ".github")
                             and not d.lower().startswith(("build", "cmake-build")))
        for name in sorted(filenames):
            yield Path(dirpath) / name


def brownfield_scan(root: Path, conv: dict) -> dict:
    build = []
    for marker, system in (("CMakeLists.txt", "cmake"), ("CMakePresets.json", "cmake_presets"),
                           ("premake5.lua", "premake"), ("meson.build", "meson"), ("BUILD.bazel", "bazel"),
                           ("MODULE.bazel", "bazel"), ("WORKSPACE", "bazel"), ("Cargo.toml", "cargo")):
        if (root / marker).is_file() and system not in build:
            build.append(system)
    if list(root.glob("*.sln")):
        build.append("msbuild")
    stds, fetch, warn_flags = set(), [], set()
    leaks, leak_files, layering, layering_examples, libs = 0, {}, 0, [], {}
    test_dirs, files_scanned = set(), 0
    code_root = (conv["config"].get("code_root") or "").strip("/")
    if not code_root:
        code_root = next((d for d in ("engine", "src", "source", "Source") if (root / d).is_dir()), ".")
    base = root / code_root
    modules = sorted(d.name for d in base.iterdir() if d.is_dir() and not d.name.startswith(".")
                     and d.name.lower() not in VENDOR_DIRS | TEST_DIR_NAMES | {"docs", "build", "cmake"}) \
        if base.is_dir() else []
    for path in _source_walk(root):
        rel_path = rel(path, root)
        parts = Path(rel_path).parts
        parts_lower = [p.lower() for p in parts[:-1]]
        for idx, part in enumerate(parts_lower):
            if part in TEST_DIR_NAMES:
                test_dirs.add("/".join(parts[:idx + 1]))
                break
        name = path.name
        if name == "CMakeLists.txt" or name.endswith((".cmake", ".lua", ".vcxproj")) or name == "meson.build":
            text = read_text(path) or ""
            for pat in STD_PATTERNS:
                stds.update(m.group(1) for m in re.finditer(pat, text))
            fetch += [m.group(1) for m in re.finditer(r"FetchContent_Declare\s*\(\s*([A-Za-z0-9_.-]+)", text)]
            for flag in ("-Werror", "/WX", "-Wall", "-Wextra", "/W4", "COMPILE_WARNING_AS_ERROR"):
                if flag in text:
                    warn_flags.add(flag)
            continue
        if path.suffix.lower() not in SRC_EXT:
            continue
        try:
            if path.stat().st_size > 4 * 1024 * 1024:
                continue
        except OSError:
            continue
        files_scanned += 1
        text = read_text(path) or ""
        for inc in INCLUDE_RE.findall(text):
            for token, lib in FINGERPRINTS:
                if token in inc:
                    libs[lib] = libs.get(lib, 0) + 1
        if not PLATFORM_DIRS.intersection(parts_lower):
            count = sum(1 for line in text.splitlines() if PLATFORM_MACRO_RE.match(line))
            if count:
                leaks += count
                leak_files[rel_path] = count
        in_code_root = code_root == "." or rel_path.startswith(code_root + "/")
        if modules and in_code_root:
            inner = parts[len(Path(code_root).parts) if code_root != "." else 0:]
            if len(inner) >= 2 and inner[0] in modules and inner[0].lower() in LAYER_RANKS:
                own = LAYER_RANKS[inner[0].lower()]
                for inc in INCLUDE_RE.findall(text):
                    comps = inc.split("/")
                    if len(comps) >= 2 and comps[0] == Path(code_root).name and code_root != ".":
                        comps = comps[1:]
                    target = comps[0] if len(comps) >= 2 else None
                    if target and target in modules and target.lower() in LAYER_RANKS and \
                            LAYER_RANKS[target.lower()] > own:
                        layering += 1
                        if len(layering_examples) < 20:
                            layering_examples.append(f"{rel_path} -> {inc}")
    deps = {"vcpkg": [], "conan": [], "submodules": [], "fetchcontent": sorted(set(fetch))}
    if (root / "vcpkg.json").is_file():
        try:
            manifest = json.loads((root / "vcpkg.json").read_text(encoding="utf-8"))
            for dep in manifest.get("dependencies", []):
                dep_name = dep if isinstance(dep, str) else (dep or {}).get("name")
                if dep_name:
                    deps["vcpkg"].append(str(dep_name))
        except (OSError, ValueError, AttributeError):
            deps["vcpkg"].append("unparseable vcpkg.json")
    if (root / "conanfile.txt").is_file():
        section = None
        for line in (read_text(root / "conanfile.txt") or "").splitlines():
            s = line.strip()
            if s.startswith("["):
                section = s
            elif section == "[requires]" and s and not s.startswith("#"):
                deps["conan"].append(s)
    if (root / "conanfile.py").is_file():
        deps["conan"] += re.findall(r"[\"']([A-Za-z0-9_.+-]+/[0-9][^\"']*)[\"']", read_text(root / "conanfile.py") or "")
    if (root / ".gitmodules").is_file():
        deps["submodules"] = re.findall(r"^\s*path\s*=\s*(.+?)\s*$", read_text(root / ".gitmodules") or "", re.M)
    std_values = sorted(stds, key=lambda s: (not s.isdigit(), int(s) if s.isdigit() else 0, s))
    vendored = sorted(d.name + "/" for d in root.iterdir() if d.is_dir() and d.name.lower() in VENDOR_DIRS)
    return {
        "schema_version": 1, "scanned_utc": utc_now(), "build_systems": build,
        "cxx_standard": {"values": std_values,
                         "max": max((int(s) for s in std_values if s.isdigit()), default=None)},
        "dependencies": deps, "third_party_libs": dict(sorted(libs.items())), "vendored_dirs": vendored,
        "test_dirs": sorted(test_dirs), "code_root": code_root, "modules": modules,
        "platform_ifdef_leaks": {"count": leaks, "top_files": dict(sorted(leak_files.items(),
                                                                         key=lambda kv: (-kv[1], kv[0]))[:20])},
        "layering": {"upward_includes": layering, "examples": layering_examples},
        "warning_flags": sorted(warn_flags), "source_files_scanned": files_scanned,
        "host_build_cmd": conv["config"].get("build_cmd"), "host_test_cmd": conv["config"].get("test_cmd"),
    }


def _inherit_subsystems(profile: dict, scan: dict) -> list:
    libs = scan["third_party_libs"]
    notes = []

    def inherit(key, found):
        if found:
            text = f"inherited: {' + '.join(found)} (detected by include fingerprint)"
            profile["subsystems"][key]["choice"] = text
            notes.append((key, text))
    inherit("platform_layer", [n for n in ("sdl3",) if n in libs])
    inherit("gpu_api", [n for n in ("vulkan", "d3d12", "metal") if n in libs])
    inherit("ecs", [n for n in ("entt", "flecs") if n in libs])
    inherit("physics", [n for n in ("jolt", "box2d") if n in libs])
    inherit("audio", [n for n in ("miniaudio",) if n in libs])
    inherit("ui", [n for n in ("dear_imgui",) if n in libs])
    inherit("asset_pipeline", [n for n in ("cgltf", "meshoptimizer", "ktx") if n in libs])
    inherit("test_framework", [n for n in ("googletest", "catch2", "doctest") if n in libs])
    deps = scan["dependencies"]
    pm = [k for k in ("vcpkg", "conan", "submodules", "fetchcontent") if deps[k]]
    if pm:
        text = f"inherited: {' + '.join(pm)} (detected from manifests)"
        profile["subsystems"]["package_manager"]["choice"] = text
        notes.append(("package_manager", text))
    return notes


def cmd_adopt(args, host: HostEnv) -> int:
    root = Path(args.root).resolve()
    if not root.is_dir():
        raise CtlError(f"--root {root} is not a directory")
    eng = root / ".engine"
    caps, conv, providers = compute_discovery(root, host)
    scan = brownfield_scan(root, conv)
    if (eng / "profile.json").exists():
        save_discovery(root, caps, conv, providers)
        write_json(eng / "brownfield-scan.json", scan)
        append_progress(root, load_json(eng / "profile.json").get("engine_name", "Engine"), "M0", "re-adopt-scan",
                        ["brownfield-scan.json, host-conventions.json, host-capabilities.json and "
                         "content-providers.json regenerated; profile, milestones and ADRs left untouched"])
        print(dumps({"command": "adopt", "rescanned": True, "root": str(root),
                     "platform_ifdef_leaks": scan["platform_ifdef_leaks"]["count"],
                     "layering_violations": scan["layering"]["upward_includes"]}), end="")
        return EXIT_OK
    name = _engine_name(args.name, conv, root)
    warnings = []
    verify_rel = "scripts/verify.py" if not (root / "scripts" / "verify.py").exists() else "scripts/engine_verify.py"
    check_cmd = f"python3 {verify_rel}"
    adr_dir = root / conv["config"]["adr_dir"]
    existing = adr_files(adr_dir)
    # Infer before writing anything: a bad prompt or genre leaves the repository untouched.
    profile, ms = infer_all(args.prompt, args.genre, None, None, None, "autonomous", name,
                            next_adr_number(adr_dir, eng / "adr"), "brownfield", caps, check_cmd,
                            conv["definition_of_done"], conv["config"])
    save_discovery(root, caps, conv, providers)
    write_json(eng / "brownfield-scan.json", scan)
    write_json(eng / "pruning.json", prune_profile(profile))
    src_verify = skeleton_dir() / "scripts" / "verify.py"
    copied = []
    if src_verify.is_file():
        if (root / verify_rel).exists():
            warnings.append(f"{verify_rel} already exists; left untouched")
        else:
            res = copy_skeleton(root, name, False, only={"scripts/verify.py"},
                                dest_map={"scripts/verify.py": verify_rel})
            copied = res["copied"]
    else:
        warnings.append(f"skeleton verify.py not found at {src_verify}; run gen-verify once it exists")
    inherited = _inherit_subsystems(profile, scan)
    protected = list(scan["vendored_dirs"])
    if (root / ".claude").is_dir():
        protected.append(".claude/")
    protected += conv["instruction_files"]
    profile["brownfield"] = {
        "scan_file": ".engine/brownfield-scan.json",
        "baseline": {"warnings": 0, "platform_ifdef_leaks": scan["platform_ifdef_leaks"]["count"],
                     "layering_violations": scan["layering"]["upward_includes"], "failing_tests": 0,
                     "sanitizer_suppressions": 0},
        "ratchet": True, "protected_paths": uniq(protected)}
    inherited_rows = [f"`{k}`: {t} — Accepted (inherited)" for k, t in inherited]
    proposed_rows = [f"`{k}`: {profile['subsystems'][k]['choice']} — Proposed default; adopt with `new-adr` "
                     f"when introduced" for k in SUBSYSTEMS if k not in dict(inherited)]

    def body(adr_id, supersedes):
        return build_adr(
            adr_id, "Adopt existing architecture as baseline", "Accepted",
            f"Existing repository adopted brown-field. Build systems: {', '.join(scan['build_systems']) or 'none detected'}; "
            f"C++ standard values: {', '.join(scan['cxx_standard']['values']) or 'none detected'}; "
            f"{scan['platform_ifdef_leaks']['count']} platform-macro leaks and "
            f"{scan['layering']['upward_includes']} upward includes counted statically. Existing ADR files in "
            f"`{conv['config']['adr_dir']}` ({len(existing)} found) are authoritative and are not duplicated.",
            "Keep the existing architecture as the baseline. Inherited decisions:\n\n" + _bullets(inherited_rows) +
            "\n\nDefaults for subsystems not present in the code:\n\n" + _bullets(proposed_rows),
            ["no rewrite risk: change happens behind strangler seams", "ratchet gate prevents regressions"],
            ["legacy warnings and leaks remain until milestones pay them down"],
            ["baseline counts are static until `verify.py --bless ratchet` measures warnings, failing tests "
             "and sanitizer suppressions"],
            ["characterization tests + strangler seam per milestone", "keep the legacy path and roll back",
             "co_architect mode: the human decides"], 0, profile,
            "Gates: configure, build, unit, ratchet (M0 Adoption harness).",
            [("Rewrite on the skeleton", "throws away working code; the M0 skeleton is never copied over existing code")],
            supersedes)
    adr = write_adr(root, conv, "adopt-existing-architecture-as-baseline", "baseline", body)
    for key in SUBSYSTEMS:
        profile["subsystems"][key]["adr"] = adr["id"]
    write_json(eng / "profile.json", profile)
    write_json(eng / "milestones.json", ms)
    append_progress(root, name, "M0", "adopt", [
        f"build systems: {', '.join(scan['build_systems']) or 'none'}",
        f"baseline: leaks {scan['platform_ifdef_leaks']['count']}, upward includes {scan['layering']['upward_includes']}",
        f"ADR {adr['id']} in {conv['config']['adr_dir']}; verify script {verify_rel}"])
    errors, val_warnings = validate_root(root)
    print(dumps({"command": "adopt", "root": str(root), "engine_name": name, "genre": profile["genre"],
                 "adr": adr["id"], "verify_script": verify_rel, "copied": copied,
                 "milestones": [m["id"] for m in ms["milestones"]], "baseline": profile["brownfield"]["baseline"],
                 "protected_paths": profile["brownfield"]["protected_paths"], "warnings": warnings,
                 "validate": {"ok": not errors, "errors": errors, "warnings": val_warnings}}), end="")
    return EXIT_OK if not errors else EXIT_FAIL


# ----------------------------------------------------------------------------------------------
# validate (schema + semantic + host-conventions consistency)
# ----------------------------------------------------------------------------------------------

CONTRACT_FILES = [("profile", "profile.json"), ("milestones", "milestones.json"),
                  ("host-capabilities", "host-capabilities.json"), ("host-conventions", "host-conventions.json"),
                  ("content-providers", "content-providers.json")]
WRITE_RANK = {"auto": 0, "ask_major": 1, "ask_all": 2}


def _milestone_semantics(ms: list) -> list:
    errors = []
    ids = [m.get("id") for m in ms]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        errors.append(f"milestones: duplicate ids {dup}")
    by_id = {m.get("id"): m for m in ms}
    for m in ms:
        for dep in m.get("depends_on", []):
            if dep not in by_id:
                errors.append(f"milestones: {m.get('id')} depends on unknown {dep}")
    state = {}

    def visit(node, stack):
        if state.get(node) == 1:
            errors.append(f"milestones: dependency cycle through {' -> '.join(stack + [node])}")
            return
        if state.get(node) == 2 or node not in by_id:
            return
        state[node] = 1
        for dep in by_id[node].get("depends_on", []):
            visit(dep, stack + [node])
        state[node] = 2
    for mid in ids:
        visit(mid, [])
    if not ids or ids[0] != "M0":
        errors.append("milestones: M0 must be the first milestone")
    if "M_FINAL" not in by_id:
        errors.append("milestones: M_FINAL is missing")
        return errors

    def ancestors(node):
        seen, todo = set(), list(by_id.get(node, {}).get("depends_on", []))
        while todo:
            cur = todo.pop()
            if cur in seen or cur not in by_id:
                continue
            seen.add(cur)
            todo.extend(by_id[cur].get("depends_on", []))
        return seen
    final_idx = ids.index("M_FINAL")
    after = ids[final_idx + 1:]
    if after:
        if by_id["M_FINAL"].get("status") != "done":
            errors.append("milestones: M_FINAL must be last unless it is done (Day-2 milestones follow a done M_FINAL)")
        for mid in after:
            if "M_FINAL" not in ancestors(mid):
                errors.append(f"milestones: {mid} follows M_FINAL but does not depend on it")
    missing = set(ids[:final_idx]) - ancestors("M_FINAL")
    if missing:
        errors.append(f"milestones: M_FINAL does not depend (transitively) on {sorted(missing)}")
    for m in ms:
        if m.get("attempts", 0) > m.get("max_attempts", 3):
            errors.append(f"milestones: {m.get('id')} attempts exceed max_attempts")
    return errors


def validate_root(root: Path) -> tuple:
    eng = root / ".engine"
    errors, warnings, docs = [], [], {}
    for kind, fname in CONTRACT_FILES:
        path = eng / fname
        if not path.is_file():
            errors.append(f"{fname}: missing")
            continue
        try:
            docs[kind] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"{fname}: invalid JSON: {exc}")
            continue
        errors += [f"{fname}: {e}" for e in schema_errors(kind, docs[kind])]
    profile, mdoc = docs.get("profile"), docs.get("milestones")
    conv, providers = docs.get("host-conventions"), docs.get("content-providers")
    ms = (mdoc or {}).get("milestones", []) if isinstance(mdoc, dict) else []
    if mdoc is not None:
        errors += _milestone_semantics(ms)
    if isinstance(providers, dict):
        for role, entry in (providers.get("roles") or {}).items():
            bindings = (entry or {}).get("bindings") or []
            if not bindings or bindings[-1].get("kind") != "procedural_fallback":
                errors.append(f"content-providers.json: role {role} does not end in a procedural_fallback binding")
    if isinstance(profile, dict):
        xr_mode, targets = profile.get("xr_mode"), profile.get("xr_targets") or []
        if (xr_mode != "none") != bool(targets):
            errors.append("profile.json: xr_mode != none must hold exactly when xr_targets is non-empty")
        all_bps = {bp for m in ms for bp in m.get("required_blueprints", [])}
        all_gates = {g for m in ms for g in m.get("gates", [])}
        if profile.get("world_scale") == LWC and "world-ecs-and-lwc" not in all_bps:
            errors.append("semantic: large_world_64bit requires a milestone with world-ecs-and-lwc")
        if profile.get("determinism", "none") != "none" and "replay" not in all_gates:
            errors.append("semantic: determinism != none requires a milestone gating replay")
        if (profile.get("origin") == "brownfield") != ("brownfield" in profile):
            errors.append("profile.json: origin brownfield must hold exactly when the brownfield block is present")
        if profile.get("origin") == "brownfield":
            if not (eng / "brownfield-scan.json").is_file():
                errors.append("brownfield: .engine/brownfield-scan.json missing")
            if "ratchet" not in all_gates:
                errors.append("brownfield: no milestone gates ratchet")
        if mdoc is not None and profile.get("engine_name") != mdoc.get("engine_name"):
            errors.append("semantic: profile.engine_name != milestones.engine_name")
        perf = profile.get("performance") or {}
        if isinstance(perf.get("target_fps"), int) and isinstance(perf.get("frame_budget_ms"), (int, float)):
            if abs(perf["frame_budget_ms"] - round(1000.0 / perf["target_fps"], 2)) > 0.005:
                errors.append("semantic: frame_budget_ms must equal round(1000 / target_fps, 2)")
        for key, choice in (profile.get("subsystems") or {}).items():
            adr_id = (choice or {}).get("adr")
            if adr_id and conv is not None and find_adr(root, adr_id, conv) is None:
                errors.append(f"adr: {adr_id} referenced by subsystems.{key} not found")
    for m in ms:
        for entry in m.get("fallback_history", []):
            if conv is not None and find_adr(root, entry.get("adr"), conv) is None:
                errors.append(f"adr: {entry.get('adr')} in {m.get('id')} fallback_history not found")
    if isinstance(conv, dict) and "config" in conv and "policies" in conv:
        names = {r.get("name") for r in conv.get("roles", [])}
        for section in ("role_bindings", "review_roles"):
            for key, value in (conv.get(section) or {}).items():
                if value is not None and value not in names:
                    errors.append(f"host-conventions.json: {section}.{key} names unknown role {value!r}")
        mode = conv["config"].get("automation_mode")
        if mode in AUTOMATION_POLICIES:
            want_write, want_commit = AUTOMATION_POLICIES[mode]
            if WRITE_RANK.get(conv["policies"].get("write_policy"), 0) < WRITE_RANK[want_write]:
                errors.append(f"host-conventions.json: write_policy weaker than host automation mode {mode}")
            if want_commit == "ask" and conv["policies"].get("commit_policy") != "ask":
                errors.append(f"host-conventions.json: commit_policy must be ask under automation mode {mode}")
        for fname in conv.get("instruction_files", []):
            if not (root / fname).is_file():
                warnings.append(f"host-conventions.json: instruction file {fname} no longer exists (re-run discover-host)")
        dod = conv.get("definition_of_done") or {}
        if dod.get("heading") and ms and not any(dod["heading"] in d for d in ms[-1].get("deliverables", [])):
            warnings.append("host Definition of Done is not referenced by the last milestone's deliverables")
    return errors, warnings


def cmd_validate(args, host: HostEnv) -> int:
    root = Path(args.root).resolve()
    if not (root / ".engine").is_dir():
        raise CtlError(f"no .engine/ directory under {root}")
    errors, warnings = validate_root(root)
    print(dumps({"command": "validate", "ok": not errors, "errors": errors, "warnings": warnings}), end="")
    return EXIT_OK if not errors else EXIT_FAIL


# ----------------------------------------------------------------------------------------------
# new-adr, extend, escalate, gen-verify, record-m0
# ----------------------------------------------------------------------------------------------

def _load_profile_optional(root: Path):
    path = root / ".engine" / "profile.json"
    return load_json(path) if path.is_file() else None


def cmd_new_adr(args, host: HostEnv) -> int:
    root = Path(args.root).resolve()
    if not root.is_dir():
        raise CtlError(f"--root {root} is not a directory")
    conv = load_conventions(root)
    if args.supersedes:
        if not re.fullmatch(r"ADR-\d{4}", args.supersedes):
            raise CtlError("--supersedes must look like ADR-NNNN")
        if find_adr(root, args.supersedes, conv) is None:
            raise CtlError(f"--supersedes {args.supersedes}: ADR file not found")
    profile = _load_profile_optional(root)
    ladder = [args.decision or args.title, args.fallback] if args.fallback else []

    def body(adr_id, supersedes):
        return build_adr(adr_id, args.title, args.status, args.context or "Recorded with `architect_ctl.py new-adr`.",
                         args.decision or args.title, ladder=ladder, rung=0, profile=profile,
                         supersedes=supersedes)
    info = write_adr(root, conv, slugify(args.title), args.title, body, supersede=args.supersedes)
    if args.supersedes and info.get("superseded") != args.supersedes:
        raise CtlError(f"{info['id']} written, but no Status line found to mark in {args.supersedes}", EXIT_FAIL, info)
    if profile:
        append_progress(root, profile["engine_name"], "-", "adr", [f"{info['id']}: {args.title}"])
    print(dumps({"command": "new-adr", **info}), end="")
    return EXIT_OK


def _load_ms(root: Path) -> dict:
    return load_json(root / ".engine" / "milestones.json")


def _default_gates(blueprints, capabilities, profile) -> list:
    gates = list(BASE_GATES)
    if profile.get("origin") == "brownfield":
        gates.append("ratchet")
    bps = set(blueprints)
    if profile.get("determinism", "none") != "none" and bps & {"world-ecs-and-lwc", PHY, NET, NAV, INP}:
        gates.append("replay")
    if bps & {R, UI, ANI, FG}:
        gates.append("visual")
    if bps & {"hal-rhi-and-shaders", FG, R}:
        gates.append("gpu_validation")
    if bps & {"jobs-and-threading", NET}:
        gates.append("tsan")
    if INP in bps and profile.get("xr_mode", "none") != "none":
        gates.append("xr_stereo")
    if "assets-providers-and-cooker" in bps or capabilities:
        gates.append("asset_lint")
    return ordered(gates, GATES)


def _feature_adr_body(feature, blueprints, gates, ids, profile):
    bp = blueprints[0]
    ladder = LADDERS[bp]

    def body(adr_id, supersedes):
        return build_adr(adr_id, f"Extend: {feature}", "Accepted",
                         f"Day-2 extension requested: \"{feature}\". Milestones {', '.join(ids)} implement it.",
                         f"Implement the feature with blueprints {', '.join(blueprints)}; gates {', '.join(gates)}.",
                         ["the feature lands through the same verified milestone loop"],
                         ["M_FINAL scope grows by this feature"],
                         [f"milestones {', '.join(ids)} added"], ladder, 0, profile,
                         f"Gates: {', '.join(gates)}.", supersedes=supersedes)
    return body


def cmd_extend(args, host: HostEnv) -> int:
    root = Path(args.root).resolve()
    eng = root / ".engine"
    mdoc = _load_ms(root)
    profile = load_json(eng / "profile.json")
    conv = load_conventions(root)
    if args.approve:
        return _extend_approve(root, args.approve, mdoc, profile, conv)
    if not args.feature:
        raise CtlError("extend needs --feature TEXT (or --approve SLUG)")
    blueprints = split_csv(args.blueprints) or [d for d in classify_domains(args.feature) if d in BLUEPRINTS]
    if not blueprints:
        raise CtlError("cannot infer blueprints from --feature; pass --blueprints a,b")
    bad = [b for b in blueprints if b not in BLUEPRINTS]
    caps = split_csv(args.capabilities)
    bad += [c for c in caps if c not in ROLES]
    gates = split_csv(args.gates) or _default_gates(blueprints, caps, profile)
    bad += [g for g in gates if g not in GATES]
    if bad:
        raise CtlError(f"unknown blueprint/capability/gate value(s): {', '.join(bad)}")
    ms = mdoc["milestones"]
    by_id = {m["id"]: m for m in ms}
    if "M_FINAL" not in by_id:
        raise CtlError("milestones.json has no M_FINAL")
    nums = [int(m["id"][1:]) for m in ms if m["id"][1:].isdigit()]
    new_id = f"M{max(nums) + 1 if nums else 1}"
    proposal = conv["policies"]["change_process"]["kind"] == "proposal_dir"
    slug = slugify(args.feature)
    if proposal and (eng / "proposals" / f"{slug}.json").exists():
        raise CtlError(f"proposal {slug} already exists")
    final = by_id["M_FINAL"]
    check = final["headless_check_cmd"].rsplit(" --milestone", 1)[0]
    status = "blocked" if proposal else "pending"
    if final["status"] == "done":
        depends, insert_at = [ms[-1]["id"]], len(ms)
    else:
        idx = ms.index(final)
        depends, insert_at = ([ms[idx - 1]["id"]] if idx > 0 else []), idx
    milestone = _milestone(new_id, f"Extend: {args.feature}"[:120], f"Day-2 feature: {args.feature}", blueprints,
                           gates, [f"{args.feature} implemented behind its blueprint seams",
                                   "tests covering the new behaviour", "all listed gates green"],
                           depends, caps, "engine-builder", check, profile)
    milestone["status"] = status
    ms.insert(insert_at, milestone)
    if final["status"] != "done":
        final["depends_on"] = uniq(final["depends_on"] + [new_id])
        final["gates"] = ordered(set(final["gates"]) | set(gates), GATES)
        final["required_capabilities"] = ordered(set(final["required_capabilities"]) | set(caps), ROLES)
    out = {"command": "extend", "milestones": [new_id], "status": status, "blueprints": blueprints, "gates": gates}
    if proposal:
        host_dir = conv["policies"]["change_process"]["path"]
        (eng / "proposals").mkdir(parents=True, exist_ok=True)
        meta = {"slug": slug, "feature": args.feature, "milestones": [new_id], "blueprints": blueprints,
                "capabilities": caps, "gates": gates, "status": "proposed", "created_utc": utc_now(),
                "host_proposal_dir": host_dir}
        write_json(eng / "proposals" / f"{slug}.json", meta)
        (eng / "proposals" / f"{slug}.md").write_text(
            f"# Change proposal: {args.feature}\n\nStatus: proposed\n\n"
            f"Host change process: proposal directory `{host_dir}`. Mirror this proposal there with the host's own "
            f"process, then approve with `architect_ctl.py extend --root . --approve {slug}`.\n\n"
            f"## Milestones\n\n- {new_id} (blocked until approval), depends on {', '.join(depends) or 'nothing'}\n\n"
            f"## Blueprints\n\n{_bullets(blueprints)}\n\n## Capabilities\n\n{_bullets(caps)}\n\n"
            f"## Gates\n\n{_bullets(gates)}\n", encoding="utf-8")
        out.update(proposal=f".engine/proposals/{slug}.md", approve_cmd=f"extend --approve {slug}")
    else:
        adr = write_adr(root, conv, f"extend-{slug}", args.feature,
                        _feature_adr_body(args.feature, blueprints, gates, [new_id], profile))
        out["adr"] = adr["id"]
    write_json(eng / "milestones.json", mdoc)
    append_progress(root, profile["engine_name"], new_id, "extend-proposed" if proposal else "extend",
                    [f"feature: {args.feature}", f"blueprints: {', '.join(blueprints)}", f"status: {status}"])
    print(dumps(out), end="")
    return EXIT_OK


def _extend_approve(root: Path, slug: str, mdoc: dict, profile: dict, conv: dict) -> int:
    eng = root / ".engine"
    meta_path = eng / "proposals" / f"{slug}.json"
    if not meta_path.is_file():
        raise CtlError(f"no proposal {slug} under .engine/proposals/")
    meta = load_json(meta_path)
    if meta.get("status") != "proposed":
        raise CtlError(f"proposal {slug} is {meta.get('status')}, not proposed")
    unblocked = []
    for m in mdoc["milestones"]:
        if m["id"] in meta["milestones"] and m["status"] == "blocked":
            m["status"] = "pending"
            unblocked.append(m["id"])
    adr = write_adr(root, conv, f"extend-{slug}", meta["feature"],
                    _feature_adr_body(meta["feature"], meta["blueprints"], meta["gates"], meta["milestones"], profile))
    meta.update(status="approved", approved_utc=utc_now(), adr=adr["id"])
    write_json(meta_path, meta)
    with (eng / "proposals" / f"{slug}.md").open("a", encoding="utf-8") as fh:
        fh.write(f"\nApproved {meta['approved_utc']} ({adr['id']}).\n")
    write_json(eng / "milestones.json", mdoc)
    append_progress(root, profile["engine_name"], ",".join(meta["milestones"]), "extend-approved",
                    [f"proposal {slug} approved; {adr['id']}", f"unblocked: {', '.join(unblocked) or 'none'}"])
    print(dumps({"command": "extend", "approved": slug, "adr": adr["id"], "unblocked": unblocked}), end="")
    return EXIT_OK


def _consumed_path(consumed_dir: Path, milestone: str) -> Path:
    """Unique archive name: <ID>-<UTC stamp>[-n].json, never overwriting an earlier escalation record."""
    stamp = re.sub(r"[^0-9A-Za-z]", "", utc_now())
    path, n = consumed_dir / f"{milestone}-{stamp}.json", 1
    while path.exists():
        n += 1
        path = consumed_dir / f"{milestone}-{stamp}-{n}.json"
    return path


def cmd_escalate(args, host: HostEnv) -> int:
    root = Path(args.root).resolve()
    eng = root / ".engine"
    esc_path = eng / "escalations" / f"{args.milestone}.json"
    if not esc_path.is_file():
        raise CtlError(f"no escalation file {rel(esc_path, root)}")
    esc = load_json(esc_path)
    mdoc = _load_ms(root)
    profile = load_json(eng / "profile.json")
    conv = load_conventions(root)
    m = next((x for x in mdoc["milestones"] if x["id"] == args.milestone), None)
    if m is None:
        raise CtlError(f"unknown milestone {args.milestone}")
    reason = esc.get("reason") or "; ".join(str(r) for r in esc.get("reasons", [])) if isinstance(esc, dict) else ""
    consumed_dir = eng / "escalations" / "consumed"
    consumed_dir.mkdir(parents=True, exist_ok=True)
    bp = m["required_blueprints"][0] if m["required_blueprints"] else None
    ladder, cur = design_ladder(bp, profile) if bp else ([], 0)
    history = m.get("fallback_history", [])
    sub_key = BLUEPRINT_SUBSYSTEM.get(bp)
    if not (sub_key and sub_key in profile.get("subsystems", {})) and history:
        # Ladders without a profile subsystem (rendering, core, jobs, input, verification): position from history.
        last = history[-1].get("to")
        cur = ladder.index(last) if last in ladder else cur + len(history)
    if not bp or cur + 1 >= len(ladder):
        m["status"] = "blocked"
        write_json(eng / "milestones.json", mdoc)
        esc_path.replace(_consumed_path(consumed_dir, args.milestone))
        message = (f"fallback ladder exhausted for {args.milestone}" + (f" ({bp})" if bp else " (no blueprint ladder)") +
                   ": milestone blocked; switch to co_architect mode and hand the decision to the human")
        append_progress(root, profile["engine_name"], args.milestone, "escalation-exhausted", [message, reason or "no reason recorded"])
        print(dumps({"command": "escalate", "milestone": args.milestone, "status": "blocked", "exhausted": True,
                     "message": message}), end="")
        print(message, file=sys.stderr)
        return EXIT_ESCALATE
    frm, to = ladder[cur], ladder[cur + 1]
    if sub_key and sub_key not in profile.get("subsystems", {}):
        sub_key = None
    old = m["fallback_history"][-1]["adr"] if m["fallback_history"] else (
        profile["subsystems"][sub_key]["adr"] if sub_key else None)
    nxt = ladder[cur + 2] if cur + 2 < len(ladder) else EXHAUSTED

    def body(adr_id, supersedes):
        return build_adr(adr_id, f"Fallback for {args.milestone} ({bp}): {to}", "Accepted",
                         f"{args.milestone} failed {m.get('attempts', 3)} attempts on rung {cur} ({frm}). "
                         f"Escalation reason: {reason or 'not recorded'}.",
                         f"Step {bp} one rung down: use **{to}** instead of {frm}.",
                         ["the milestone can proceed on a simpler, proven rung"],
                         [f"capability of rung {cur} ({frm}) is deferred"],
                         ["attempts reset to 0; base_commit kept by builder_ctl"], ladder, cur + 1, profile,
                         f"Gates of {args.milestone}: {', '.join(m['gates'])}.", supersedes=supersedes)
    info = write_adr(root, conv, f"fallback-{args.milestone.lower()}-{slugify(bp)}-rung-{cur + 1}",
                     to, body, supersede=old)
    m["fallback_history"].append({"adr": info["id"], "from": frm, "to": to, "utc": utc_now()})
    m.update(attempts=0, status="pending", fallback_option=nxt)
    if sub_key:
        profile["subsystems"][sub_key] = {"choice": to, "adr": info["id"], "fallback": nxt}
        profile["updated_utc"] = utc_now()
        write_json(eng / "profile.json", profile)
    write_json(eng / "milestones.json", mdoc)
    esc_path.replace(_consumed_path(consumed_dir, args.milestone))
    append_progress(root, profile["engine_name"], args.milestone, "escalated",
                    [f"{bp}: {frm} -> {to} ({info['id']}, supersedes {old or 'none'})"])
    print(dumps({"command": "escalate", "milestone": args.milestone, "status": "pending", "adr": info["id"],
                 "superseded": info.get("superseded"), "from": frm, "to": to, "fallback_option": nxt}), end="")
    return EXIT_OK


def _verify_target(root: Path):
    """Verify script recorded in milestones.json headless_check_cmd, else None (nothing recorded)."""
    path = root / ".engine" / "milestones.json"
    if path.is_file():
        for m in load_json(path).get("milestones", []):
            match = re.match(r"python3?\s+(\S+\.py)\b", m.get("headless_check_cmd", ""))
            if match:
                return match.group(1)
    return None


def cmd_gen_verify(args, host: HostEnv) -> int:
    root = Path(args.root).resolve()
    src = skeleton_dir() / "scripts" / "verify.py"
    if not src.is_file():
        raise CtlError(f"skeleton verify.py not found at {src}")
    target = _verify_target(root)
    if target is None:
        # No contract records which script is the engine's: never overwrite a host-owned scripts/verify.py.
        target = "scripts/verify.py"
        if (root / target).exists() and not args.force:
            raise CtlError(f"{target} exists and .engine/milestones.json does not record it as the engine's verify "
                           f"script; it may belong to the host. Run init/adopt first, or re-run with --force to "
                           f"overwrite it", EXIT_USAGE)
    profile = _load_profile_optional(root)
    name = (profile or {}).get("engine_name") or sanitize_engine_name(root.name)
    res = copy_skeleton(root, name, True, only={"scripts/verify.py"}, dest_map={"scripts/verify.py": target})
    print(dumps({"command": "gen-verify", "written": res["copied"]}), end="")
    return EXIT_OK


def cmd_record_m0(args, host: HostEnv) -> int:
    root = Path(args.root).resolve()
    eng = root / ".engine"
    ev_path = eng / "evidence" / "M0.json"
    evidence = load_json(ev_path)
    errs = validate_instance(evidence, {"$ref": "#/$defs/evidence"}, load_schema("milestones"))
    if errs or not isinstance(evidence, dict):
        raise CtlError("evidence/M0.json fails the evidence schema", EXIT_FAIL, {"errors": errs})
    mdoc = _load_ms(root)
    m0 = next((m for m in mdoc["milestones"] if m["id"] == "M0"), None)
    if m0 is None:
        raise CtlError("milestones.json has no M0")
    missing = [g for g in m0["gates"] if g not in evidence["gates_passed"]]
    problems = [f"gate {g} not passed" for g in missing]
    for key in ("tests_failed", "sanitizer_errors", "gpu_validation_errors"):
        if evidence[key]:
            problems.append(f"{key} = {evidence[key]}")
    if problems:
        raise CtlError("M0 evidence incomplete: " + "; ".join(problems), EXIT_FAIL, {"problems": problems})
    conv = load_conventions(root)
    policy = conv["policies"]["commit_policy"]
    try:   # the requested mode is the other half of min(requested, host): co_architect always asks
        requested = json.loads((root / ".engine" / "profile.json").read_text(encoding="utf-8")).get("mode")
    except (OSError, ValueError):
        requested = None
    if requested == "co_architect":
        policy = "ask"
    if policy != "auto" and not args.commit_approved:
        raise CtlError(f"commit approval required ({'co_architect session' if requested == 'co_architect' else 'host commit_policy is ask'}); "
                       "re-run with --commit-approved after the human approves", EXIT_FAIL)
    rc, out, err = host.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=str(root))
    if rc != 0 or out.strip() != "true":
        raise CtlError(f"{root} is not a git work tree")
    rc, status, err = host.run(["git", "status", "--porcelain"], cwd=str(root))
    if status.strip():
        for argv in (["git", "add", "-A"], ["git", "commit", "-m", M0_COMMIT_MESSAGE]):
            rc, out, err = host.run(argv, cwd=str(root), timeout=300)
            if rc != 0:
                raise CtlError(f"{' '.join(argv[:2])} failed (hooks are never bypassed): {(err or out).strip()}",
                               EXIT_FAIL)
    rc, sha, err = host.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(root))
    if rc != 0:
        raise CtlError("no commit to record (empty repository and nothing to commit)", EXIT_FAIL)
    sha = sha.strip()
    m0["status"] = "done"
    m0["evidence"] = dict(evidence, commit=sha)
    write_json(eng / "milestones.json", mdoc)
    append_progress(root, mdoc["engine_name"], "M0", "done", [f"commit {sha}", f"gates: {', '.join(m0['gates'])}"])
    for argv in (["git", "add", "--", ".engine/milestones.json", ".engine/progress.md"],
                 ["git", "commit", "-m", "M0: record evidence (engine-architect)"]):
        rc, out, err = host.run(argv, cwd=str(root), timeout=300)
        if rc != 0:
            raise CtlError(f"{' '.join(argv[:2])} failed recording evidence: {(err or out).strip()}", EXIT_FAIL)
    print(dumps({"command": "record-m0", "commit": sha, "status": "done", "commit_policy": policy}), end="")
    return EXIT_OK


# ----------------------------------------------------------------------------------------------
# probe-host / discover-* / infer command wrappers and CLI
# ----------------------------------------------------------------------------------------------

def cmd_probe_host(args, host: HostEnv) -> int:
    root = Path(args.root).resolve()
    caps = probe_host(host, args.compile_check)
    errs = schema_errors("host-capabilities", caps)
    if errs:
        raise CtlError("probe result failed schema validation", EXIT_FAIL, {"errors": errs})
    write_json(Path(args.out) if args.out else root / ".engine" / "host-capabilities.json", caps)
    print(dumps(caps), end="")
    return EXIT_OK


def cmd_discover_host(args, host: HostEnv) -> int:
    root = Path(args.root).resolve()
    if not root.is_dir():
        raise CtlError(f"--root {root} is not a directory")
    conv = discover_host(root)
    errs = schema_errors("host-conventions", conv)
    if errs:
        raise CtlError("host conventions failed schema validation", EXIT_FAIL, {"errors": errs})
    write_json(root / ".engine" / "host-conventions.json", conv)
    print(dumps(conv), end="")
    return EXIT_OK


def cmd_discover_providers(args, host: HostEnv) -> int:
    root = Path(args.root).resolve()
    if not root.is_dir():
        raise CtlError(f"--root {root} is not a directory")
    doc = discover_providers(root, host, args.skills_dir, args.mcp_manifest, args.cli_candidates)
    errs = schema_errors("content-providers", doc)
    if errs:
        raise CtlError("content providers failed schema validation", EXIT_FAIL, {"errors": errs})
    write_json(root / ".engine" / "content-providers.json", doc)
    print(dumps(doc), end="")
    return EXIT_OK


def cmd_infer(args, host: HostEnv) -> int:
    profile, ms = infer_all(args.prompt, args.genre, args.team_size, args.months, split_csv(args.platforms) or None,
                            args.mode, sanitize_engine_name(args.name or "Engine"))
    errs = [f"profile: {e}" for e in schema_errors("profile", profile)] + [
        f"milestones: {e}" for e in schema_errors("milestones", ms)] + _milestone_semantics(ms["milestones"])
    if errs:
        raise CtlError("inferred documents failed validation", EXIT_FAIL, {"errors": errs})
    print(dumps({"profile": profile, "milestones": ms, "pruning": prune_profile(profile)}), end="")
    return EXIT_OK


def cmd_prune(args, host: HostEnv) -> int:
    root = Path(args.root).resolve()
    prof_p = root / ".engine" / "profile.json"
    if not prof_p.is_file():
        raise CtlError(f"{prof_p} not found; run init or adopt first", EXIT_USAGE)
    profile = json.loads(prof_p.read_text(encoding="utf-8"))
    no_skel = args.no_skeleton or not (root / "engine" / "core").is_dir()
    pruning = prune_profile(profile, no_skeleton=no_skel)
    if args.write:
        write_json(root / ".engine" / "pruning.json", pruning)
    print(dumps(pruning), end="")
    return EXIT_OK if not pruning["conflicts"] else EXIT_FAIL


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="architect_ctl.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(name, func, help_text):
        p = sub.add_parser(name, help=help_text, description=help_text)
        p.set_defaults(func=func)
        return p

    p = add("probe-host", cmd_probe_host, "Probe compilers, build tools, GPU/XR backends and sanitizers; writes "
            ".engine/host-capabilities.json (or --out).")
    p.add_argument("--root", required=True)
    p.add_argument("--compile-check", action="store_true", help="compile a C++23 TU and sanitizer programs")
    p.add_argument("--out")
    p = add("discover-host", cmd_discover_host, "Detect the host repository's agent framework (roles, rules, config, "
            "process); writes only .engine/host-conventions.json.")
    p.add_argument("--root", required=True)
    p = add("discover-providers", cmd_discover_providers, "Bind the 8 content capability roles to discovered "
            "providers; writes .engine/content-providers.json.")
    p.add_argument("--root", required=True)
    p.add_argument("--skills-dir", action="append", help="skills directory to scan (repeatable)")
    p.add_argument("--mcp-manifest", help="JSON list of {server, tool, description, input_schema}")
    p.add_argument("--cli-candidates", help="JSON list of executable names or paths")
    p = add("prune", cmd_prune, "Evaluate the reference-architecture catalog for .engine/profile.json: kept, "
            "seam_only and crossed_off modules, effective defaults, gates, constraints, conflicts (exit 1 on "
            "conflicts).")
    p.add_argument("--root", required=True)
    p.add_argument("--write", action="store_true", help="also write .engine/pruning.json")
    p.add_argument("--no-skeleton", action="store_true", help="treat the project as having no M0 skeleton")
    p = add("infer", cmd_infer, "Dry-run: print the inferred profile and milestones JSON; writes nothing.")
    p.add_argument("--prompt", required=True)
    p.add_argument("--genre")
    p.add_argument("--team-size", type=int)
    p.add_argument("--months", type=float)
    p.add_argument("--platforms")
    p.add_argument("--mode", choices=["autonomous", "co_architect"], default="autonomous")
    p.add_argument("--name")
    p = add("init", cmd_init, "Green-field: probe, discover, infer, write the .engine contract and ADRs, copy the M0 "
            "skeleton, validate. co_architect mode stops after the profile (stage 1); re-running init in "
            "co_architect mode while milestones.json is absent completes it (stage 2).")
    p.add_argument("--root", required=True)
    p.add_argument("--prompt", required=True)
    p.add_argument("--mode", choices=["autonomous", "co_architect"], default="autonomous")
    p.add_argument("--name")
    p.add_argument("--genre")
    p.add_argument("--team-size", type=int)
    p.add_argument("--months", type=float)
    p.add_argument("--platforms")
    p.add_argument("--no-skeleton", action="store_true")
    p.add_argument("--force", action="store_true")
    p.add_argument("--accept-scope-risk", action="store_true",
                   help="autonomous mode only: scaffold even when the scope verdict is not proceed (human-accepted risk)")
    p = add("adopt", cmd_adopt, "Brown-field: scan an existing repository without modifying any existing file.")
    p.add_argument("--root", required=True)
    p.add_argument("--prompt", required=True)
    p.add_argument("--name")
    p.add_argument("--genre")
    p = add("validate", cmd_validate, "Schema + semantic + host-conventions checks of .engine/.")
    p.add_argument("--root", required=True)
    p = add("new-adr", cmd_new_adr, "Write the next ADR in the host ADR directory; --supersedes marks the old ADR's "
            "Status line (the only permitted edit of an old ADR).")
    p.add_argument("--root", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--status", choices=["Proposed", "Accepted"], default="Proposed")
    p.add_argument("--supersedes")
    p.add_argument("--context")
    p.add_argument("--decision")
    p.add_argument("--fallback")
    p = add("extend", cmd_extend, "Day-2: append milestones before M_FINAL (or after a done M_FINAL); host proposal "
            "process => blocked until --approve.")
    p.add_argument("--root", required=True)
    p.add_argument("--feature")
    p.add_argument("--blueprints")
    p.add_argument("--capabilities")
    p.add_argument("--gates")
    p.add_argument("--approve", metavar="SLUG")
    p = add("escalate", cmd_escalate, "Step the milestone's first blueprint one fallback rung down (exit 3 when the "
            "ladder is exhausted).")
    p.add_argument("--root", required=True)
    p.add_argument("--milestone", required=True)
    p = add("gen-verify", cmd_gen_verify, "(Re)write the verify script from the skeleton copy.")
    p.add_argument("--force", action="store_true",
                   help="overwrite scripts/verify.py even when no milestones.json records it as the engine's")
    p.add_argument("--root", required=True)
    p = add("record-m0", cmd_record_m0, "Record M0 done from .engine/evidence/M0.json and commit (policy-gated).")
    p.add_argument("--root", required=True)
    p.add_argument("--commit-approved", action="store_true")
    return parser


def main(argv=None, host: HostEnv | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args, host or HostEnv())
    except SchemaError as exc:
        print(f"error: schema not supported by the restricted validator: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except CtlError as exc:
        if exc.payload is not None:
            print(dumps({"error": str(exc), **exc.payload}), end="")
        print(f"error: {exc}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
