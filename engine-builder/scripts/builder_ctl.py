#!/usr/bin/env python3
"""engine-builder control CLI: milestone state machine, verification bookkeeping and asset briefs.

Stdlib only, Python >= 3.9. Reads and mutates the `.engine/` contract of a TARGET engine repository.
The builder may change only `status`, `attempts`, `base_commit` and `evidence` of a milestone; every
other contract change is an engine-architect job.

Commands: status, next, preflight, start, record-pass, record-fail, brief, log, validate.
Exit codes: 0 ok, 1 check failed, 2 usage/contract error, 3 escalation required.

Git safety: commits never pass --no-verify; a failed attempt is stashed (`git stash push
--include-untracked`) before `git reset --hard <base_commit>`; the CLI never runs `git clean`, never
touches ignored files and never drops a stash.

record-fail details:
- Commits made during the attempt (HEAD != base_commit) are kept by a durable ref
  `refs/engine-builder/<ID>/attempt-<n>-<sha12>`, then folded into the stash (soft reset to base first),
  so `git stash show -p` shows the whole attempt and `git stash apply` replays it on base_commit.
- The host `rollback_strategy` is advisory: the CLI always stashes before the reset, also for
  `reset_hard` (a superset that keeps the attempt recoverable); the output says so in `notes`.
- With commit_policy auto, the state commit cannot contain its own SHA: afterwards
  `.engine/milestones.json` differs from HEAD only by `base_commit` (.engine/-exempt, committed with the
  next state commit). A rejected state commit is unstaged and reported in `warnings`.

record-pass rejects stale evidence: `evidence.commit` must resolve to HEAD and the evidence file must be
newer than every uncommitted change outside .engine/.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

EXIT_OK, EXIT_FAIL, EXIT_USAGE, EXIT_ESCALATE = 0, 1, 2, 3

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = SKILL_ROOT / "assets" / "schemas"
BLUEPRINT_DIR = SKILL_ROOT / "references" / "blueprints"
TOOL = "engine-builder"
MAX_ATTEMPTS = 3
PROBE_MAX_AGE = timedelta(hours=24)
CLOCK_SKEW = timedelta(minutes=5)

ROLES = ["mesh_3d", "skeletal_anim_3d", "texture_paint_3d", "material_pbr", "sprite_2d", "audio_sfx",
         "terrain_world", "pbr_math"]
GATES = ["configure", "build", "unit", "sanitizers", "tsan", "replay", "asset_lint", "visual", "gpu_validation",
         "xr_stereo", "perf", "ratchet"]
FORMATS = ["glb", "gltf", "mtlx", "openpbr_json", "png", "exr", "wav", "ttf", "otf", "atlas_json",
           "heightfield_exr", "reference_formula"]

# Shared table 1: blueprint -> module paths in the target repository.
MODULE_PATHS = {
    "core-memory-and-cpp23": ["engine/core/", "engine/memory/"],
    "jobs-and-threading": ["engine/jobs/"],
    "world-ecs-and-lwc": ["engine/ecs/", "engine/sim/", "engine/streaming/"],
    "hal-rhi-and-shaders": ["engine/platform/", "engine/rhi/", "engine/shaders/"],
    "frame-graph-and-gpu-driven": ["engine/renderer/"],
    "rendering-2d-and-3d": ["engine/renderer/features/", "engine/vfx/"],
    "math-physics-and-determinism": ["engine/math/", "engine/physics/"],
    "input-haptics-and-xr": ["engine/input/", "engine/xr/"],
    "networking-and-multiplayer": ["engine/net/"],
    "navigation-ai-and-crowds": ["engine/ai/"],
    "animation-2d-and-3d": ["engine/animation/"],
    "audio-and-spatial-dsp": ["engine/audio/"],
    "ui-text-and-hud": ["engine/ui/"],
    "assets-providers-and-cooker": ["engine/assets/", "engine/io/", "engine/tools/", "tools/asset-pipeline/"],
    "gameplay-scripting-and-editor": ["engine/scripting/", "engine/editor/", "game/src/"],
    "verification-profiling-and-ci": ["tests/", "tools/validators/", "scripts/"],
}
BLUEPRINTS = list(MODULE_PATHS)
REVIEW_KEYS = ["architecture", "qa", "security", "performance"]

DEFAULT_POLICIES = {
    "write_policy": "auto",
    "commit_policy": "auto",
    "rollback_strategy": "stash_then_reset",
    "change_process": {"kind": "none", "path": None},
    "session_checkpoint": None,
    "never_bypass_hooks": True,
}

# Asset brief data.
# JSON formats carry a compound suffix because asset_lint picks its checker by suffix and fails a file it
# cannot lint: a plain .json target could otherwise never be validated.
FORMAT_SUFFIXES = {
    "glb": (".glb",), "gltf": (".gltf",), "mtlx": (".mtlx",), "openpbr_json": (".openpbr.json",), "png": (".png",),
    "exr": (".exr",), "wav": (".wav",), "ttf": (".ttf",), "otf": (".otf",), "atlas_json": (".atlas.json",),
    "heightfield_exr": (".exr",), "reference_formula": (".md", ".txt", ".formula.json"),
}
PBR_SLOTS = {"base_color": "srgb", "normal": "linear", "orm": "linear", "roughness": "linear",
             "metallic": "linear", "height": "linear"}
ROLE_COLOR_SLOTS = {
    "mesh_3d": ["base_color", "normal", "orm"],
    "skeletal_anim_3d": ["base_color", "normal", "orm"],
    "texture_paint_3d": ["base_color", "normal", "orm", "roughness", "metallic", "height"],
    "material_pbr": ["base_color", "normal", "orm", "roughness", "metallic", "height"],
    "sprite_2d": ["base_color"],
    "audio_sfx": [],
    "terrain_world": ["base_color", "normal", "height"],
    "pbr_math": [],
}
ROLE_ACCEPTANCE = {
    "mesh_3d": [
        "glTF 2.0 file loads with zero validation errors",
        "glTF 2.0 axes: +Y up, the asset's front faces +Z, right-handed, 1 unit = 1 m (the cook turns +Z to "
        "conventions.forward_axis; never pre-rotate)",
        "MikkTSpace tangents present on every normal-mapped primitive",
        "no degenerate (zero-area) triangles",
    ],
    "skeletal_anim_3d": [
        "glTF 2.0 skin and animations load with zero validation errors",
        "every vertex has at most max_influences bone weights and the weights sum to 1",
        "every clip is named and has a non-zero duration",
        "glTF 2.0 axes: +Y up, the asset's front faces +Z, right-handed, 1 unit = 1 m (the cook turns +Z to "
        "conventions.forward_axis; never pre-rotate)",
    ],
    "texture_paint_3d": [
        "every texture is tagged with the color space listed in color_spaces",
        "normal maps use the declared normal_map_y convention",
        "texture dimensions equal the budgeted resolution",
    ],
    "material_pbr": [
        "material parses as the declared format (OpenPBR 1.1 JSON or MaterialX 1.39)",
        "every referenced texture exists under assets/raw/ with the color space listed in color_spaces",
        "metalness and roughness values lie in [0, 1]",
    ],
    "sprite_2d": [
        "PNG is 8-bit RGBA with straight (non-premultiplied) alpha unless notes say otherwise",
        "every atlas frame rectangle lies inside the image and no two frames overlap",
        "every frame declares its pivot",
    ],
    "audio_sfx": [
        "PCM WAV with the budgeted sample rate and channel count",
        "no clipped samples (peak below 0 dBFS)",
        "duration within the budgeted duration_s",
    ],
    "terrain_world": [
        "heightfield is single-channel linear float with heights in meters",
        "+Y up, right-handed, 1 unit = 1 m",
        "tile edges match their neighbours (no seams)",
    ],
    "pbr_math": [
        "every symbol is defined with its unit and range",
        "formula is energy conserving for the stated parameter ranges",
        "a numeric reference value is given for at least one input set",
    ],
}
DELEGATION = {
    "sibling_skill": "invoke the skill at {locator} with the brief {brief}; it must write only {target}",
    "mcp_tool": "call the MCP tool {locator} with the JSON content of {brief} as its argument; it must write only "
                "{target}",
    "agent_role": "spawn the host role {locator} as a subagent with the brief {brief}; it must write only {target}",
}
# procedural_fallback: the M0 generator (`procedural_assets.py --out DIR [--lint-with LINT]`) does not read briefs;
# it writes a fixed, byte-identical calibration set. Stand-in per (role, format): (file, sidecar files to copy).
PROCEDURAL_OUT = "build/procedural"
LINT_SCRIPT = "tools/validators/asset_lint.py"
PROCEDURAL_STANDINS = {
    ("mesh_3d", "glb"): ("calibration_spheres.glb", ()),
    ("skeletal_anim_3d", "glb"): ("skinned_cylinder.glb", ()),
    ("texture_paint_3d", "png"): ("checker_base_color.png", (".meta.json",)),
    ("sprite_2d", "png"): ("font_atlas.png", (".meta.json",)),
    ("audio_sfx", "wav"): ("tone_440hz.wav", ()),
}
HAND_AUTHORED = {
    ("material_pbr", "openpbr_json"): "write the OpenPBR 1.1 parameter JSON by hand (plain text, parameters from "
                                      "the brief; texture references only to files that already exist under "
                                      "assets/raw/)",
    ("material_pbr", "mtlx"): "write the MaterialX 1.39 document by hand (plain XML, parameters from the brief)",
    ("sprite_2d", "atlas_json"): "write the atlas JSON by hand for the PNG this milestone ships, in the format of the "
                                 "generator's font_atlas.atlas.json ({image, width, height, frames: [{name, x, y, "
                                 "w, h, pivot}]}; it names font_atlas.png, so it cannot be copied as is)",
}


class CtlError(Exception):
    """Error carrying a process exit code and an optional JSON payload."""

    def __init__(self, message: str, code: int = EXIT_USAGE, payload: dict | None = None):
        super().__init__(message)
        self.code = code
        self.payload = payload


class SchemaError(Exception):
    """The schema itself uses a keyword the restricted validator does not implement."""


# ----------------------------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------------------------

def utc_now() -> str:
    fixed = os.environ.get("BUILDER_CTL_FIXED_UTC")
    if fixed:
        return fixed
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(text: str) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    value = text.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def dumps(obj) -> str:
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def emit(obj) -> None:
    sys.stdout.write(dumps(obj))


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(obj), encoding="utf-8")


def load_json(path: Path, code: int = EXIT_USAGE):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CtlError(f"missing file: {path}", code)
    except (OSError, ValueError) as exc:
        raise CtlError(f"cannot read JSON {path}: {exc}", code)


def one_line(text: str) -> str:
    return " ".join(str(text).split())


def rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


# ----------------------------------------------------------------------------------------------
# Restricted JSON-Schema validator (same keyword subset as engine-architect; no external packages)
# ----------------------------------------------------------------------------------------------

SCHEMA_KEYWORDS = {"$schema", "$id", "title", "description", "type", "enum", "const", "required", "properties",
                   "additionalProperties", "items", "minItems", "maxItems", "uniqueItems", "minimum", "maximum",
                   "minLength", "pattern", "$ref", "$defs"}
TYPE_NAMES = {"null", "boolean", "integer", "number", "string", "array", "object"}
SCHEMA_FILES = {
    "profile": "profile.schema.json",
    "milestones": "milestones.schema.json",
    "host-capabilities": "host-capabilities.schema.json",
    "host-conventions": "host-conventions.schema.json",
    "content-providers": "content-providers.schema.json",
    "asset-request-brief": "asset-request-brief.schema.json",
}
_SCHEMA_CACHE: dict = {}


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
            raise SchemaError(f"{where}: invalid pattern: {exc}")


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _type_ok(value, t: str) -> bool:
    if t == "null":
        return value is None
    if t == "boolean":
        return isinstance(value, bool)
    if t == "integer":
        if isinstance(value, bool):
            return False
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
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
        target = (root.get("$defs") or {}).get(schema["$ref"][len("#/$defs/"):])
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


def load_schema(kind: str) -> dict:
    if kind not in _SCHEMA_CACHE:
        schema = load_json(SCHEMA_DIR / SCHEMA_FILES[kind])
        check_schema(schema, f"{SCHEMA_FILES[kind]}#")
        _SCHEMA_CACHE[kind] = schema
    return _SCHEMA_CACHE[kind]


def schema_errors(kind: str, data) -> list:
    return validate_instance(data, load_schema(kind))


def evidence_errors(data) -> list:
    errs = validate_instance(data, {"$ref": "#/$defs/evidence"}, load_schema("milestones"))
    if not errs and not isinstance(data, dict):
        errs = ["$: evidence must be an object, not null"]
    return errs


# ----------------------------------------------------------------------------------------------
# Contract loading and semantic checks
# ----------------------------------------------------------------------------------------------

def engine_dir(root: Path) -> Path:
    eng = root / ".engine"
    if not eng.is_dir():
        raise CtlError(f"no .engine/ directory under {root}; invoke engine-architect (init or adopt) first",
                       EXIT_USAGE)
    return eng


def load_milestones(root: Path) -> dict:
    path = engine_dir(root) / "milestones.json"
    if not path.is_file():
        raise CtlError("missing .engine/milestones.json; invoke engine-architect", EXIT_USAGE)
    mdoc = load_json(path)
    errs = schema_errors("milestones", mdoc)
    if errs:
        raise CtlError(".engine/milestones.json fails its schema", EXIT_USAGE, {"errors": errs})
    return mdoc


def save_milestones(root: Path, mdoc: dict) -> None:
    errs = schema_errors("milestones", mdoc)
    if errs:
        raise CtlError("refusing to write a milestones.json that fails its schema", EXIT_USAGE, {"errors": errs})
    write_json(root / ".engine" / "milestones.json", mdoc)


def load_optional(root: Path, kind: str, fname: str):
    path = root / ".engine" / fname
    if not path.is_file():
        return None
    data = load_json(path)
    errs = schema_errors(kind, data)
    if errs:
        raise CtlError(f".engine/{fname} fails its schema", EXIT_USAGE, {"errors": errs})
    return data


def load_conventions(root: Path):
    return load_optional(root, "host-conventions", "host-conventions.json")


def effective_policies(conv) -> dict:
    pol = json.loads(json.dumps(DEFAULT_POLICIES))
    if isinstance(conv, dict):
        pol.update(conv.get("policies") or {})
    return pol


def find_milestone(mdoc: dict, mid: str) -> dict:
    for m in mdoc["milestones"]:
        if m["id"] == mid:
            return m
    raise CtlError(f"unknown milestone {mid}", EXIT_USAGE)


def milestone_semantics(ms: list) -> list:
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
    state: dict = {}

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
        if m.get("attempts", 0) > m.get("max_attempts", MAX_ATTEMPTS):
            errors.append(f"milestones: {m.get('id')} attempts exceed max_attempts")
    return errors


def validate_contract(root: Path, require_capabilities: bool = False) -> tuple:
    """Validate every .engine file present. Returns (errors, docs)."""
    eng = engine_dir(root)
    errors, docs = [], {}
    files = [("profile", "profile.json", True), ("milestones", "milestones.json", True),
             ("host-capabilities", "host-capabilities.json", require_capabilities),
             ("host-conventions", "host-conventions.json", False),
             ("content-providers", "content-providers.json", False)]
    for kind, fname, required in files:
        path = eng / fname
        if not path.is_file():
            if required:
                hint = "run engine-architect probe-host" if kind == "host-capabilities" else "invoke engine-architect"
                errors.append(f"{fname}: missing ({hint})")
            continue
        try:
            docs[kind] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"{fname}: invalid JSON: {exc}")
            continue
        errors += [f"{fname}: {e}" for e in schema_errors(kind, docs[kind])]
    for path in sorted((eng / "evidence").glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"evidence/{path.name}: invalid JSON: {exc}")
            continue
        errors += [f"evidence/{path.name}: {e}" for e in evidence_errors(data)]
    for path in sorted((eng / "briefs").glob("*.json")):
        if re.fullmatch(r"AB-[0-9]{4}\.round[0-9]+\.json", path.name):
            continue  # re-export round diagnostics (asset_lint report), not briefs
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"briefs/{path.name}: invalid JSON: {exc}")
            continue
        errs = schema_errors("asset-request-brief", data)
        errors += [f"briefs/{path.name}: {e}" for e in errs]
        if not errs and f"{data['brief_id']}.json" != path.name:
            errors.append(f"briefs/{path.name}: brief_id {data['brief_id']} does not match the file name")
        if not errs and not data["target_path"].lower().endswith(FORMAT_SUFFIXES[data["format"]]):
            errors.append(f"briefs/{path.name}: target_path must end in {' or '.join(FORMAT_SUFFIXES[data['format']])} "
                          f"for format {data['format']}")
    profile, mdoc = docs.get("profile"), docs.get("milestones")
    conv, providers = docs.get("host-conventions"), docs.get("content-providers")
    ms = mdoc.get("milestones", []) if isinstance(mdoc, dict) else []
    if isinstance(mdoc, dict) and isinstance(ms, list):
        errors += milestone_semantics([m for m in ms if isinstance(m, dict)])
    if isinstance(providers, dict):
        for role, entry in sorted((providers.get("roles") or {}).items()):
            bindings = (entry or {}).get("bindings") or []
            if not bindings or bindings[-1].get("kind") != "procedural_fallback":
                errors.append(f"content-providers.json: role {role} does not end in a procedural_fallback binding")
    if isinstance(profile, dict) and isinstance(ms, list):
        good = [m for m in ms if isinstance(m, dict)]
        all_bps = {bp for m in good for bp in m.get("required_blueprints", [])}
        all_gates = {g for m in good for g in m.get("gates", [])}
        if (profile.get("xr_mode") != "none") != bool(profile.get("xr_targets")):
            errors.append("profile.json: xr_mode != none must hold exactly when xr_targets is non-empty")
        if profile.get("world_scale") == "large_world_64bit" and "world-ecs-and-lwc" not in all_bps:
            errors.append("semantic: large_world_64bit requires a milestone with world-ecs-and-lwc")
        if profile.get("determinism", "none") != "none" and "replay" not in all_gates:
            errors.append("semantic: determinism != none requires a milestone gating replay")
        if (profile.get("origin") == "brownfield") != ("brownfield" in profile):
            errors.append("profile.json: origin brownfield must hold exactly when the brownfield block is present")
        if isinstance(mdoc, dict) and profile.get("engine_name") != mdoc.get("engine_name"):
            errors.append("semantic: profile.engine_name != milestones.engine_name")
    if isinstance(conv, dict):
        names = {r.get("name") for r in conv.get("roles", []) if isinstance(r, dict)}
        for section in ("role_bindings", "review_roles"):
            for key, value in sorted((conv.get(section) or {}).items()):
                if value is not None and value not in names:
                    errors.append(f"host-conventions.json: {section}.{key} names unknown role {value!r}")
    return errors, docs


# ----------------------------------------------------------------------------------------------
# Git helpers
# ----------------------------------------------------------------------------------------------

def git(cwd: Path, *args, check: bool = True, timeout: int = 600) -> subprocess.CompletedProcess:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=timeout,
                              env=env)
    except FileNotFoundError:
        raise CtlError("git is not installed or not on PATH", EXIT_FAIL)
    if check and proc.returncode != 0:
        raise CtlError(f"git {' '.join(args)} failed (hooks are never bypassed): "
                       f"{(proc.stderr or proc.stdout).strip()}", EXIT_FAIL)
    return proc


class Repo:
    """Git work tree that contains the engine root (which may be a subdirectory)."""

    def __init__(self, root: Path):
        proc = git(root, "rev-parse", "--show-toplevel", check=False)
        if proc.returncode != 0:
            raise CtlError(f"{root} is not inside a git work tree", EXIT_FAIL)
        self.root = root.resolve()
        self.top = Path(proc.stdout.strip()).resolve()
        prefix = self.root.relative_to(self.top).as_posix()
        self.prefix = "" if prefix == "." else prefix + "/"

    def run(self, *args, check: bool = True) -> subprocess.CompletedProcess:
        return git(self.top, *args, check=check)

    def head(self, short: bool = False):
        args = ["rev-parse", "--short", "HEAD"] if short else ["rev-parse", "HEAD"]
        proc = self.run(*args, check=False)
        return proc.stdout.strip() if proc.returncode == 0 else None

    def exempt(self, checkpoint) -> list:
        """Top-relative paths the builder itself writes: .engine/ and the host checkpoint file."""
        paths = [self.prefix + ".engine"]
        if checkpoint:
            paths.append(self.prefix + checkpoint)
        return paths

    def changed_files(self, exempt: list) -> list:
        out = self.run("status", "--porcelain=v1", "-z", "--untracked-files=all").stdout
        parts = out.split("\0")
        files, i = [], 0
        while i < len(parts):
            entry = parts[i]
            i += 1
            if len(entry) < 4:
                continue
            code, path = entry[:2], entry[3:]
            if code[0] in "RC":
                i += 1
            if any(path == e or path.startswith(e.rstrip("/") + "/") for e in exempt):
                continue
            files.append(path)
        return sorted(set(files))


# ----------------------------------------------------------------------------------------------
# progress.md, checkpoint and state snapshots
# ----------------------------------------------------------------------------------------------

def append_progress(root: Path, engine_name: str, milestone: str, event: str, bullets: list) -> None:
    path = root / ".engine" / "progress.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for b in bullets:
        for line in str(b).splitlines() or [""]:
            lines.append(line if line.startswith("- ") else f"- {line}")
    head = "" if path.exists() else (f"# Engine progress log: {engine_name}\n\nAppend-only session log. "
                                     "Entry heading: `## <utc> <skill> <milestone> <event>`.\n")
    with path.open("a", encoding="utf-8") as fh:
        fh.write(f"{head}\n## {utc_now()} {TOOL} {milestone} {event}\n\n" + "\n".join(lines) + "\n")


def checkpoint_path(root: Path, conv):
    """Relative path of the host session checkpoint when it exists as a file inside the root."""
    name = effective_policies(conv).get("session_checkpoint")
    if not name or Path(name).is_absolute() or ".." in Path(name).parts:
        return None
    return name if (root / name).is_file() else None


def append_checkpoint(root: Path, conv, milestone: str, event: str, detail: str):
    name = checkpoint_path(root, conv)
    if name is None:
        return None
    path = root / name
    text = path.read_text(encoding="utf-8")
    sep = "" if (not text or text.endswith("\n")) else "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(f"{sep}- {utc_now()} {TOOL} {milestone} {event}: {one_line(detail)}\n")
    return name


def snapshot_state(root: Path, checkpoint) -> dict:
    snap = {}
    eng = root / ".engine"
    for path in sorted(eng.rglob("*")):
        if path.is_file():
            snap[path.relative_to(root).as_posix()] = path.read_bytes()
    if checkpoint and (root / checkpoint).is_file():
        snap[checkpoint] = (root / checkpoint).read_bytes()
    return snap


def restore_state(root: Path, snap: dict) -> None:
    for name, data in snap.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


# ----------------------------------------------------------------------------------------------
# Readiness, bindings, host-rule matching
# ----------------------------------------------------------------------------------------------

def ready_milestones(ms: list) -> list:
    done = {m["id"] for m in ms if m["status"] == "done"}
    return [m for m in ms if m["status"] in ("pending", "in_progress") and all(d in done for d in m["depends_on"])]


def pick_next(ms: list):
    ready = ready_milestones(ms)
    if not ready:
        return None
    resumed = [m for m in ready if m["status"] == "in_progress"]
    return (resumed or ready)[0]


def blockers(ms: list) -> dict:
    status = {m["id"]: m["status"] for m in ms}
    stuck = [m["id"] for m in ms if m["status"] in ("blocked", "escalated", "failed")]
    waiting = {}
    for m in ms:
        if m["status"] in ("pending", "in_progress"):
            open_deps = [d for d in m["depends_on"] if status.get(d) != "done"]
            if open_deps:
                waiting[m["id"]] = [f"{d} ({status.get(d, 'unknown')})" for d in open_deps]
    return {"stuck": stuck, "waiting": waiting}


def all_finished(ms: list) -> bool:
    return all(m["status"] in ("done", "superseded") for m in ms)


def choose_binding(bindings: list, fmt=None):
    """Highest priority wins; verified wins ties; then earlier list position."""
    cands = [(i, b) for i, b in enumerate(bindings) if fmt is None or fmt in b.get("formats_out", [])]
    if not cands:
        return None
    return max(cands, key=lambda ib: (ib[1].get("priority", 0), bool(ib[1].get("verified")), -ib[0]))[1]


def _expand_braces(pattern: str) -> list:
    match = re.search(r"\{([^{}]*)\}", pattern)
    if not match:
        return [pattern]
    out = []
    for alt in match.group(1).split(","):
        out.extend(_expand_braces(pattern[:match.start()] + alt + pattern[match.end():]))
    return out


def _segments_match(gsegs: list, psegs: list, literal: bool) -> bool:
    if not psegs:
        return True
    if not gsegs:
        return literal
    head = gsegs[0]
    if head == "**":
        return _segments_match(gsegs[1:], psegs, literal) or _segments_match(gsegs, psegs[1:], literal)
    if fnmatch.fnmatchcase(psegs[0], head):
        return _segments_match(gsegs[1:], psegs[1:], literal)
    return False


def glob_matches_module(glob: str, module_path: str) -> bool:
    """True when the host rule glob can match a file inside module_path (a directory, '/'-terminated).

    `**` matches any number of path segments; `*`, `?` and bracket classes match inside one segment (fnmatch);
    `{a,b}` alternatives are expanded; a glob ending in '/' means everything below it; a literal glob
    without wildcards also matches when it names a parent directory of the module.
    """
    psegs = [s for s in module_path.strip("/").split("/") if s]
    for pattern in _expand_braces(glob.strip()):
        pattern = pattern[2:] if pattern.startswith("./") else pattern.lstrip("/")
        if pattern.endswith("/"):
            pattern += "**"
        gsegs = [s for s in pattern.split("/") if s]
        if not gsegs:
            continue
        literal = not any(ch in pattern for ch in "*?[")
        if _segments_match(gsegs, psegs, literal):
            return True
    return False


def applicable_rules(conv, module_paths: list) -> list:
    if not isinstance(conv, dict):
        return []
    hits = []
    for rule in conv.get("rules", []):
        globs = rule.get("paths") or []
        if not globs or any(glob_matches_module(g, p) for g in globs for p in module_paths):
            hits.append(rule["file"])
    return sorted(set(hits))


# ----------------------------------------------------------------------------------------------
# Commands
# ----------------------------------------------------------------------------------------------

def cmd_status(args) -> int:
    root = Path(args.root).resolve()
    mdoc = load_milestones(root)
    ms = mdoc["milestones"]
    rows = [("ID", "STATUS", "ATTEMPTS", "GATES", "TITLE")]
    for m in ms:
        rows.append((m["id"], m["status"], f"{m['attempts']}/{m['max_attempts']}", ",".join(m["gates"]), m["title"]))
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    out = [f"engine: {mdoc['engine_name']}"]
    for r in rows:
        out.append("  ".join(r[i].ljust(widths[i]) for i in range(4)) + "  " + r[4])
    nxt = pick_next(ms)
    if nxt is not None:
        out.append(f"next: {nxt['id']} ({nxt['title']})")
    elif all_finished(ms):
        out.append("next: none (all milestones done)")
    else:
        info = blockers(ms)
        out.append("next: none ready; stuck: " + (", ".join(info["stuck"]) or "none") +
                   "; waiting: " + (", ".join(f"{k} on {'/'.join(v)}" for k, v in info["waiting"].items()) or "none"))
    sys.stdout.write("\n".join(out) + "\n")
    return EXIT_OK


def cmd_next(args) -> int:
    root = Path(args.root).resolve()
    mdoc = load_milestones(root)
    ms = mdoc["milestones"]
    m = pick_next(ms)
    if m is None:
        if all_finished(ms):
            emit({"command": "next", "milestone": None, "all_done": True,
                  "message": "all milestones are done; invoke engine-architect extend for Day-2 work"})
            return EXIT_OK
        info = blockers(ms)
        message = ("no milestone is ready; stuck: " + (", ".join(info["stuck"]) or "none") +
                   ". Escalated milestones need engine-architect escalate; blocked ones need the human.")
        emit({"command": "next", "milestone": None, "all_done": False, "blocked": info["stuck"],
              "waiting": info["waiting"], "message": message})
        print(f"error: {message}", file=sys.stderr)
        return EXIT_FAIL
    conv = load_conventions(root)
    providers = load_optional(root, "content-providers", "content-providers.json")
    bps = m["required_blueprints"]
    module_paths = {bp: MODULE_PATHS[bp] for bp in bps}
    flat_paths = sorted({p for bp in bps for p in MODULE_PATHS[bp]})
    capabilities = {}
    for role in m["required_capabilities"]:
        bindings = ((providers or {}).get("roles", {}).get(role) or {}).get("bindings", [])
        capabilities[role] = choose_binding(bindings) if bindings else None
    role_bindings = (conv or {}).get("role_bindings") or {}
    review = (conv or {}).get("review_roles") or {}
    dod = (conv or {}).get("definition_of_done") or {"file": None, "heading": None}
    result = {
        "command": "next",
        "milestone": m["id"],
        "title": m["title"],
        "goal": m["goal"],
        "status": m["status"],
        "attempts": m["attempts"],
        "max_attempts": m["max_attempts"],
        "depends_on": m["depends_on"],
        "deliverables": m["deliverables"],
        "gates": m["gates"],
        "headless_check_cmd": m["headless_check_cmd"],
        "fallback_option": m["fallback_option"],
        "blueprints": [str(BLUEPRINT_DIR / f"{bp}.md") for bp in bps],
        "module_paths": module_paths,
        "capabilities": capabilities,
        "content_providers_present": providers is not None,
        "delegate_roles": {bp: role_bindings.get(bp) for bp in bps},
        "review_roles": {k: review.get(k) for k in REVIEW_KEYS},
        "applicable_rules": applicable_rules(conv, flat_paths),
        "definition_of_done": {"file": dod.get("file"), "heading": dod.get("heading")},
        "policies": effective_policies(conv),
        "host_conventions_present": conv is not None,
        "catalog_scope": catalog_scope(root, bps),
    }
    emit(result)
    return EXIT_OK


def catalog_scope(root: Path, bps: list) -> dict | None:
    """Kept catalog modules this milestone builds, with their effective defaults (from .engine/pruning.json)."""
    p = root / ".engine" / "pruning.json"
    if not p.is_file():
        return None
    try:
        pr = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"error": "pruning.json is not valid JSON; re-run engine-architect prune --write"}
    bp_of = blueprint_of_modules(pr)
    kept = {m: pr.get("defaults", {}).get(m) for m in pr.get("kept", []) if bp_of.get(m) in bps}
    return {"kept_modules": kept, "do_not_build": sorted(pr.get("crossed_off", []) + pr.get("seam_only", [])),
            "constraints": pr.get("constraints", []), "conflicts": pr.get("conflicts", [])}


def blueprint_of_modules(pruning: dict) -> dict:
    """Module -> the blueprint that builds it, as engine-architect recorded it in pruning.json."""
    out = pruning.get("blueprint_of")
    return out if isinstance(out, dict) else {}


def cmd_validate(args) -> int:
    root = Path(args.root).resolve()
    errors, docs = validate_contract(root)
    emit({"command": "validate", "ok": not errors, "errors": errors, "files": sorted(docs)})
    return EXIT_FAIL if errors else EXIT_OK


def residency_check(root: Path, profile) -> dict:
    """Re-check the architect's content assumption against real cooked bytes (warning, never a gate).

    resident: all cooked content must fit half the memory budget. per_level: the largest top-level directory under
    assets/cooked/levels/ must fit it (else the whole cooked tree is compared). streamed: nothing to outgrow.
    """
    perf = (profile or {}).get("performance", {}) if isinstance(profile, dict) else {}
    residency, budget = perf.get("content_residency"), perf.get("memory_budget_mb")
    cooked = root / "assets" / "cooked"
    if not residency or not budget or not cooked.is_dir():
        return {"status": "not_checked", "residency": residency}

    def size_mb(path: Path) -> float:
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / (1024 * 1024)

    half = budget / 2
    total = round(size_mb(cooked), 1)
    levels = cooked / "levels"
    largest = round(max((size_mb(d) for d in levels.iterdir() if d.is_dir()), default=total), 1) \
        if levels.is_dir() else total
    measured = total if residency == "resident" else largest if residency == "per_level" else 0.0
    out = {"status": "ok", "residency": residency, "cooked_mb": total, "largest_level_mb": largest,
           "half_budget_mb": half}
    if residency != "streamed" and measured > half:
        nxt = "per_level" if residency == "resident" and largest <= half else "streamed"
        out.update(status="outgrown", message=(
            f"content residency '{residency}' outgrown: {measured} MB cooked against half the {budget} MB budget; "
            f"run engine-architect extend for {nxt} loading with a superseding ADR before the next milestone"))
    return out


def cmd_preflight(args) -> int:
    root = Path(args.root).resolve()
    errors, docs = validate_contract(root, require_capabilities=True)
    conv = docs.get("host-conventions") if not any(e.startswith("host-conventions.json") for e in errors) else None
    policies = effective_policies(conv)
    probe_age_h = None
    caps = docs.get("host-capabilities")
    if isinstance(caps, dict):
        probed = parse_utc(caps.get("probed_utc"))
        now = parse_utc(utc_now())
        if probed is None:
            errors.append("host-capabilities.json: probed_utc is not an ISO-8601 time; run engine-architect probe-host")
        else:
            age = now - probed
            probe_age_h = round(age.total_seconds() / 3600.0, 2)
            if age > PROBE_MAX_AGE:
                errors.append(f"host-capabilities.json: probe is {probe_age_h} h old (limit 24 h); "
                              "run engine-architect probe-host")
            elif age < -CLOCK_SKEW:
                errors.append("host-capabilities.json: probed_utc lies in the future; run engine-architect probe-host")
    dirty = []
    try:
        repo = Repo(root)
        if repo.head() is None:
            errors.append("git: repository has no commit yet")
        cp = checkpoint_path(root, conv)
        dirty = repo.changed_files(repo.exempt(cp))
        if dirty:
            errors.append("git: working tree is dirty outside .engine/: " + ", ".join(dirty))
    except CtlError as exc:
        errors.append(f"git: {exc}")
    residency = residency_check(root, docs.get("profile"))
    emit({"command": "preflight", "ok": not errors, "errors": errors, "dirty_files": dirty,
          "probe_age_hours": probe_age_h, "policies": policies, "residency": residency})
    if residency.get("status") == "outgrown":
        print(f"warning: {residency['message']}", file=sys.stderr)
    for e in errors:
        print(f"error: {e}", file=sys.stderr)
    return EXIT_FAIL if errors else EXIT_OK


def cmd_start(args) -> int:
    root = Path(args.root).resolve()
    mdoc = load_milestones(root)
    conv = load_conventions(root)
    m = find_milestone(mdoc, args.milestone)
    status = {x["id"]: x["status"] for x in mdoc["milestones"]}
    if m["status"] not in ("pending", "in_progress"):
        raise CtlError(f"{m['id']} has status {m['status']}; only pending or in_progress milestones can start",
                       EXIT_FAIL)
    open_deps = [d for d in m["depends_on"] if status.get(d) != "done"]
    if open_deps:
        raise CtlError(f"{m['id']} is not ready: depends on {', '.join(f'{d} ({status.get(d)})' for d in open_deps)}",
                       EXIT_FAIL)
    repo = Repo(root)
    head = repo.head()
    if head is None:
        raise CtlError("git repository has no commit; commit the M0 state first", EXIT_FAIL)
    if m["status"] == "in_progress" and m["base_commit"]:
        emit({"command": "start", "milestone": m["id"], "status": "in_progress", "base_commit": m["base_commit"],
              "resumed": True})
        return EXIT_OK
    cp = checkpoint_path(root, conv)
    dirty = repo.changed_files(repo.exempt(cp))
    if dirty:
        raise CtlError("working tree is dirty outside .engine/; commit or stash first", EXIT_FAIL,
                       {"dirty_files": dirty})
    m["status"] = "in_progress"
    m["base_commit"] = head
    save_milestones(root, mdoc)
    append_progress(root, mdoc["engine_name"], m["id"], "start",
                    [f"title: {m['title']}", f"base_commit: {head}", f"attempt: {m['attempts'] + 1}/{MAX_ATTEMPTS}",
                     f"gates: {', '.join(m['gates'])}"])
    written = append_checkpoint(root, conv, m["id"], "start", f"base {head[:12]}")
    emit({"command": "start", "milestone": m["id"], "status": "in_progress", "base_commit": head, "resumed": False,
          "checkpoint": written})
    return EXIT_OK


def evidence_staleness(repo: "Repo", evidence: dict, ev_path: Path, exempt: list) -> list:
    """Evidence must describe the code about to be committed: commit == HEAD, newer than every changed file."""
    problems = []
    head = repo.head()
    proc = repo.run("rev-parse", "--verify", "--quiet", f"{evidence['commit']}^{{commit}}", check=False)
    resolved = proc.stdout.strip() if proc.returncode == 0 else None
    if resolved != head:
        problems.append(f"evidence commit {evidence['commit']} is not HEAD {(head or 'none')[:12]} "
                        "(stale evidence: re-run scripts/verify.py)")
    ev_mtime = ev_path.stat().st_mtime_ns
    newer = sorted(f for f in repo.changed_files(exempt)
                   if (repo.top / f).is_file() and (repo.top / f).stat().st_mtime_ns > ev_mtime)
    if newer:
        problems.append("evidence is older than changed files " + ", ".join(newer) +
                        " (stale evidence: re-run scripts/verify.py)")
    return problems


def cmd_record_pass(args) -> int:
    root = Path(args.root).resolve()
    mdoc = load_milestones(root)
    conv = load_conventions(root)
    m = find_milestone(mdoc, args.milestone)
    if m["status"] != "in_progress":
        raise CtlError(f"{m['id']} has status {m['status']}; run start first (record-pass needs in_progress)",
                       EXIT_FAIL)
    ev_path = Path(args.evidence) if args.evidence else root / ".engine" / "evidence" / f"{m['id']}.json"
    if not ev_path.is_absolute():
        ev_path = root / ev_path
    if not ev_path.is_file():
        raise CtlError(f"no evidence at {rel(ev_path, root)}; run `python3 scripts/verify.py --milestone {m['id']}`",
                       EXIT_FAIL)
    evidence = load_json(ev_path, EXIT_FAIL)
    errs = evidence_errors(evidence)
    if errs:
        raise CtlError("evidence fails the evidence schema", EXIT_FAIL, {"errors": errs})
    problems = [f"gate {g} not passed" for g in m["gates"] if g not in evidence["gates_passed"]]
    for key in ("tests_failed", "gpu_validation_errors", "sanitizer_errors"):
        if evidence[key] != 0:
            problems.append(f"{key} = {evidence[key]}")
    repo = Repo(root)
    cp = checkpoint_path(root, conv)
    problems += evidence_staleness(repo, evidence, ev_path, repo.exempt(cp))
    if problems:
        raise CtlError(f"{m['id']} evidence does not satisfy the milestone: " + "; ".join(problems), EXIT_FAIL,
                       {"problems": problems})
    policies = effective_policies(conv)
    if policies["commit_policy"] == "ask" and not args.commit_approved:
        raise CtlError("commit approval required (host commit_policy is ask): show the changeset to the human, "
                       "then re-run with --commit-approved; nothing was changed", EXIT_FAIL)
    snap = snapshot_state(root, cp)
    m["status"] = "done"
    m["evidence"] = evidence
    save_milestones(root, mdoc)
    title_line = one_line(f"{m['id']}: {m['title']} ({TOOL})")
    commit_args = ["commit", "-m", title_line]
    if args.message:
        commit_args += ["-m", args.message]
    add = repo.run("add", "-A", check=False)
    proc = repo.run(*commit_args, check=False) if add.returncode == 0 else add
    if proc.returncode != 0:
        restore_state(root, snap)
        repo.run("reset", "-q", check=False)
        raise CtlError("commit failed; state restored, nothing recorded (hooks are never bypassed): " +
                       (proc.stderr or proc.stdout).strip(), EXIT_FAIL)
    sha = repo.head(short=True)
    m["evidence"] = dict(evidence, commit=sha)
    save_milestones(root, mdoc)
    append_progress(root, mdoc["engine_name"], m["id"], "pass",
                    [f"commit: {sha}", f"gates: {', '.join(m['gates'])}",
                     f"tests: {evidence['tests_passed']} passed, 0 failed"] +
                    ([f"message: {one_line(args.message)}"] if args.message else []))
    written = append_checkpoint(root, conv, m["id"], "done", f"commit {sha}")
    state_files = [".engine/milestones.json", ".engine/progress.md"] + ([written] if written else [])
    state_commit = None
    add = repo.run("add", "--", *[repo.prefix + f for f in state_files], check=False)
    proc = repo.run("commit", "-m", f"engine-state: {m['id']} done", check=False) if add.returncode == 0 else add
    warnings = []
    if proc.returncode == 0:
        state_commit = repo.head(short=True)
    else:
        warnings.append("state commit failed (state is written but uncommitted): " +
                        (proc.stderr or proc.stdout).strip())
    emit({"command": "record-pass", "milestone": m["id"], "status": "done", "commit": sha,
          "state_commit": state_commit, "commit_policy": policies["commit_policy"], "checkpoint": written,
          "warnings": warnings})
    return EXIT_OK


def _fail_history(root: Path, mid: str, count: int) -> list:
    """The last `count` fail entries of `mid` in progress.md, oldest first, one dict per attempt."""
    path = root / ".engine" / "progress.md"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    sections, cur = [], None
    head_re = re.compile(rf"^## \S+ {re.escape(TOOL)} {re.escape(mid)} (\S+)\s*$")
    fields = {"attempt": "attempt", "reason": "reason", "stash_ref": "stash_ref", "attempt_ref": "attempt_ref",
              "head_before_reset": "head_before_reset"}
    for line in text.splitlines():
        if line.startswith("## "):
            match = head_re.match(line)
            cur = None
            if match and match.group(1) == "fail":
                cur = {key: None for key in fields}
                sections.append(cur)
            continue
        if cur is None or not line.startswith("- "):
            continue
        key, sep, value = line[2:].partition(": ")
        if not sep or key not in fields:
            continue
        if key == "reason":
            cur["reason"] = value
            continue
        word = value.split()[0] if value.split() else "none"
        if key == "attempt":
            num = word.split("/")[0]
            cur["attempt"] = int(num) if num.isdigit() else None
        else:
            cur[key] = None if word == "none" else word
    return sections[-count:] if count > 0 else []


def attempt_ref_name(repo: "Repo", mid: str, attempt: int, head: str) -> str:
    name = f"refs/{TOOL}/{mid}/attempt-{attempt}-{head[:12]}"
    if repo.run("check-ref-format", name, check=False).returncode != 0:
        raise CtlError(f"cannot form a valid git ref name {name!r} for milestone {mid}", EXIT_USAGE)
    return name


def cmd_record_fail(args) -> int:
    root = Path(args.root).resolve()
    mdoc = load_milestones(root)
    conv = load_conventions(root)
    m = find_milestone(mdoc, args.milestone)
    reason = one_line(args.reason)
    if not reason:
        raise CtlError("--reason must not be empty", EXIT_USAGE)
    if m["status"] != "in_progress" or not m["base_commit"]:
        raise CtlError(f"{m['id']} must be in_progress with a base_commit (run start first); "
                       f"status is {m['status']}", EXIT_FAIL)
    repo = Repo(root)
    base = m["base_commit"]
    proc = repo.run("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}", check=False)
    if proc.returncode != 0:
        raise CtlError(f"base_commit {base} does not exist in this repository", EXIT_FAIL)
    base_full = proc.stdout.strip()
    attempt = m["attempts"] + 1
    policies = effective_policies(conv)
    cp = checkpoint_path(root, conv)
    exempt = repo.exempt(cp)
    head_before = repo.head()
    snap = snapshot_state(root, cp)
    # 1. Commits made during the attempt: keep them reachable from a durable ref, never only from the reflog.
    attempt_ref = None
    if head_before and head_before != base_full:
        attempt_ref = attempt_ref_name(repo, m["id"], attempt, head_before)
        repo.run("update-ref", "-m", f"{TOOL} {m['id']} attempt {attempt}", attempt_ref, head_before)
        # Fold the attempt's commits into the index so the stash below holds the whole attempt relative to
        # base_commit: `git stash show -p` then shows every change and `git stash apply` replays it on base.
        repo.run("reset", "-q", "--soft", base_full)
    # 2. Uncommitted (and folded-in committed) work outside .engine/ and the checkpoint: one stash entry.
    stash_sha = None
    message = f"{TOOL} {m['id']} attempt {attempt}: {reason}"
    if repo.changed_files(exempt):
        excludes = [f":(exclude){e}" for e in exempt if (repo.top / e).exists()]
        repo.run("stash", "push", "--include-untracked", "-m", message, "--", ".", *excludes)
        stash_sha = repo.run("rev-parse", "stash@{0}").stdout.strip()
    # 3. Back to base; ignored files are never touched (no git clean), stashes are never dropped.
    repo.run("reset", "-q", "--hard", base_full)
    restore_state(root, snap)
    mdoc = json.loads((root / ".engine" / "milestones.json").read_text(encoding="utf-8"))
    m = find_milestone(mdoc, args.milestone)
    m["attempts"] = attempt
    escalate = attempt >= MAX_ATTEMPTS
    m["status"] = "escalated" if escalate else "in_progress"
    save_milestones(root, mdoc)
    stash_line = (f"stash_ref: {stash_sha} (git stash list message \"{message}\"; recover with "
                  f"`git stash apply {stash_sha}`)" if stash_sha else
                  "stash_ref: none (no change outside .engine/ relative to base_commit)")
    ref_line = (f"attempt_ref: {attempt_ref} (commits made during the attempt; inspect with "
                f"`git log {base_full[:12]}..{attempt_ref}`)" if attempt_ref else
                "attempt_ref: none (no commit was made during the attempt)")
    append_progress(root, mdoc["engine_name"], m["id"], "fail",
                    [f"attempt: {attempt}/{MAX_ATTEMPTS}", f"reason: {reason}", stash_line, ref_line,
                     f"head_before_reset: {head_before}", f"reset_to: {base_full}"])
    esc_rel = None
    notes = []
    if policies["rollback_strategy"] != "stash_then_reset":
        notes.append(f"host rollback_strategy {policies['rollback_strategy']} requested; the CLI always stashes "
                     "before the reset (a superset that keeps the attempt recoverable)")
    result = {"command": "record-fail", "milestone": m["id"], "attempts": attempt, "status": m["status"],
              "stash_ref": stash_sha, "attempt_ref": attempt_ref, "head_before_reset": head_before,
              "reset_to": base_full, "commit_policy": policies["commit_policy"]}
    if escalate:
        history = _fail_history(root, m["id"], attempt)
        esc = {"milestone": m["id"], "attempts": attempt, "reasons": [h["reason"] for h in history],
               "blueprints": m["required_blueprints"], "fallback_option": m["fallback_option"],
               "stash_refs": [h["stash_ref"] for h in history], "history": history}
        esc_rel = f".engine/escalations/{m['id']}.json"
        write_json(root / esc_rel, esc)
        result["escalation_file"] = esc_rel
        result["instruction"] = f"invoke engine-architect: escalate --milestone {m['id']}"
    written = append_checkpoint(root, conv, m["id"], "escalated" if escalate else "fail",
                                f"attempt {attempt}/{MAX_ATTEMPTS}: {reason}")
    result["checkpoint"] = written
    result["state_commit"] = None
    warnings = []
    if policies["commit_policy"] == "auto":
        files = [".engine/milestones.json", ".engine/progress.md"] + ([esc_rel] if esc_rel else []) + \
                ([written] if written else [])
        paths = [repo.prefix + f for f in files]
        label = f"engine-state: {m['id']} attempt {attempt} failed" + (" (escalated)" if escalate else "")
        add = repo.run("add", "--", *paths, check=False)
        proc = repo.run("commit", "-m", label, check=False) if add.returncode == 0 else add
        if proc.returncode == 0:
            new_head = repo.head()
            m["base_commit"] = new_head
            save_milestones(root, mdoc)
            result["state_commit"] = repo.head(short=True)
            result["base_commit"] = new_head
            notes.append(".engine/milestones.json now differs from the state commit only by base_commit = that "
                         "commit; it is .engine/-exempt and goes into the next state commit")
        else:
            repo.run("reset", "-q", "--", *paths, check=False)
            warnings.append("state commit failed (state is written, unstaged and uncommitted; hooks are never "
                            "bypassed): " + (proc.stderr or proc.stdout).strip())
    result.setdefault("base_commit", m["base_commit"])
    result["warnings"] = warnings
    result["notes"] = notes
    emit(result)
    if escalate:
        print(f"escalation required: invoke engine-architect: escalate --milestone {m['id']}", file=sys.stderr)
        return EXIT_ESCALATE
    return EXIT_OK


def check_target_path(target: str, fmt: str) -> None:
    segs = target.split("/")
    if (not re.fullmatch(r"assets/raw/[A-Za-z0-9_./-]+", target) or len(segs) < 3
            or any(s in ("", ".", "..") for s in segs)):
        raise CtlError(f"target path {target!r} must be a file path inside assets/raw/ (no '..', no empty "
                       "segments, characters A-Z a-z 0-9 _ . / -)", EXIT_USAGE)
    if not target.lower().endswith(FORMAT_SUFFIXES[fmt]):
        raise CtlError(f"target path {target!r} does not end in {' or '.join(FORMAT_SUFFIXES[fmt])} "
                       f"required by format {fmt}", EXIT_USAGE)


def default_color_spaces(role: str, fmt: str) -> dict:
    if fmt in ("wav", "ttf", "otf", "reference_formula"):
        return {}
    if fmt == "heightfield_exr":
        return {"height": "linear"}
    spaces = {slot: PBR_SLOTS[slot] for slot in ROLE_COLOR_SLOTS[role]}
    if fmt == "exr":
        spaces = {slot: "linear" for slot in spaces}
    return spaces


def next_brief_id(briefs_dir: Path) -> str:
    highest = 0
    if briefs_dir.is_dir():
        for path in briefs_dir.glob("AB-*.json"):
            match = re.fullmatch(r"AB-([0-9]{4})\.json", path.name)
            if match:
                highest = max(highest, int(match.group(1)))
    if highest >= 9999:
        raise CtlError("brief ids exhausted (AB-9999 reached)", EXIT_FAIL)
    return f"AB-{highest + 1:04d}"


def locator_cmd(locator: str) -> str:
    """Shell prefix that runs a file locator: python3 for .py scripts (they may not be executable)."""
    return ("python3 " if locator.endswith(".py") else "") + shlex.quote(locator)


def delegation_for(binding: dict, brief_rel: str, target: str, role: str, fmt: str) -> tuple:
    """(instruction text, shell commands the agent can run verbatim; empty when the step is not a command)."""
    kind, locator = binding["kind"], binding["locator"]
    q_brief, q_target = shlex.quote(brief_rel), shlex.quote(target)
    if kind in DELEGATION:
        allowed = f"{target} and its sidecar {target}.meta.json" if fmt == "png" else target
        return DELEGATION[kind].format(locator=locator, brief=brief_rel, target=allowed), []
    if kind == "cli":
        cmd = f"{locator_cmd(locator)} {q_brief}"
        return f"run: {cmd}", [cmd]
    lint = f"python3 {LINT_SCRIPT} {q_target} --briefs .engine/briefs --json"
    if locator.startswith("builtin:"):
        return (f"procedural_fallback {locator} has no generator command: write {target} yourself to satisfy "
                f"every acceptance line of {brief_rel} (cite the published source of each formula; mark any value "
                "you could not confirm as probe/verify at build time), then lint it"), [lint]
    if not locator.endswith(".py"):
        return (f"procedural_fallback locator {locator} is not a known generator; satisfy {brief_rel} by hand at "
                f"{target}, then lint it"), [lint]
    generate = f"{locator_cmd(locator)} --out {PROCEDURAL_OUT} --lint-with {LINT_SCRIPT}"
    target_dir = shlex.quote(target.rsplit("/", 1)[0])
    standin = PROCEDURAL_STANDINS.get((role, fmt))
    if standin is not None:
        name, sidecars = standin
        cmds = [generate, f"mkdir -p {target_dir}",
                f"cp {shlex.quote(PROCEDURAL_OUT + '/' + name)} {q_target}"]
        cmds += [f"cp {shlex.quote(PROCEDURAL_OUT + '/' + name + ext)} {shlex.quote(target + ext)}"
                 for ext in sidecars]
        cmds.append(lint)
        return (f"run the generator (it does not read briefs; it writes a fixed deterministic calibration set to "
                f"{PROCEDURAL_OUT}/), copy the stand-in {name} to {target}, lint it, then check the budgets and "
                f"acceptance of {brief_rel}; where the stand-in misses them, add a deterministic generator for this "
                f"asset to {locator} and re-run"), cmds
    if (role, fmt) in HAND_AUTHORED:
        return (f"the generator {locator} has no stand-in for {role}/{fmt}: {HAND_AUTHORED[(role, fmt)]} at "
                f"{target} to satisfy {brief_rel}, then lint it"), [f"mkdir -p {target_dir}", lint]
    return (f"the generator {locator} has no stand-in for {role}/{fmt}: add a deterministic generator for it to "
            f"{locator} (blueprint assets-providers-and-cooker), run the commands, copy its output to {target} "
            f"and lint it"), [generate, f"mkdir -p {target_dir}", lint]


def cmd_brief(args) -> int:
    root = Path(args.root).resolve()
    mdoc = load_milestones(root)
    m = find_milestone(mdoc, args.milestone)
    check_target_path(args.target_path, args.format)
    if args.source_project_dir and not args.source_project_dir.startswith("art_source/"):
        raise CtlError("--source-project-dir must start with art_source/", EXIT_USAGE)
    providers = load_optional(root, "content-providers", "content-providers.json")
    if providers is None:
        raise CtlError("missing .engine/content-providers.json; run engine-architect discover-providers", EXIT_USAGE)
    bindings = providers["roles"][args.role]["bindings"]
    binding = choose_binding(bindings, args.format)
    if binding is None:
        raise CtlError(f"no provider bound to {args.role} emits format {args.format}; formats available: "
                       f"{sorted({f for b in bindings for f in b['formats_out']})}", EXIT_FAIL)
    warnings = []
    if args.role not in m["required_capabilities"]:
        warnings.append(f"{args.role} is not in {m['id']}.required_capabilities")
    color_spaces = default_color_spaces(args.role, args.format)
    for item in args.color_space or []:
        name, _, space = item.partition("=")
        if not name or space not in ("srgb", "linear"):
            raise CtlError(f"--color-space expects NAME=srgb|linear, got {item!r}", EXIT_USAGE)
        color_spaces[name] = space
    budgets = {}
    if args.max_triangles is not None:
        budgets["max_triangles"] = args.max_triangles
    if args.max_bones is not None:
        budgets["max_bones"] = args.max_bones
    if args.max_influences is not None:
        budgets["max_influences"] = args.max_influences
    elif args.role == "skeletal_anim_3d":
        budgets["max_influences"] = 4
    if args.resolution is not None:
        budgets["resolution"] = list(args.resolution)
    if args.texel_density is not None:
        budgets["texel_density_px_per_m"] = args.texel_density
    if args.sample_rate is not None:
        budgets["sample_rate_hz"] = args.sample_rate
    if args.channels is not None:
        budgets["channels"] = args.channels
    if args.duration is not None:
        budgets["duration_s"] = args.duration
    # asset_lint applies this brief's budgets, color_spaces and normal_map_y to target_path via --briefs.
    lint_cmd = f"python3 tools/validators/asset_lint.py {args.target_path} --briefs .engine/briefs --json"
    acceptance = [f"`{lint_cmd}` exits 0 and reports 0 errors"] + list(ROLE_ACCEPTANCE[args.role])
    if "max_triangles" in budgets:
        acceptance.append(f"triangle count <= {budgets['max_triangles']}")
    if "max_bones" in budgets:
        acceptance.append(f"bone count <= {budgets['max_bones']}")
    if "max_influences" in budgets and args.role in ("mesh_3d", "skeletal_anim_3d"):
        acceptance.append(f"bone influences per vertex <= {budgets['max_influences']}")
    if "resolution" in budgets:
        acceptance.append(f"image size == {budgets['resolution'][0]}x{budgets['resolution'][1]} px")
    if "texel_density_px_per_m" in budgets:
        acceptance.append(f"texel density >= {budgets['texel_density_px_per_m']} px/m")
    if args.format == "png":
        acceptance.append(f"the provider writes {args.target_path} and its sidecar {args.target_path}.meta.json "
                          "(color_space = color_spaces[usage], usage = the slot, normal_y = conventions.normal_map_y "
                          "for normal maps) and nothing else under assets/raw/")
    else:
        acceptance.append(f"the provider writes {args.target_path} and nothing else under assets/raw/")
    brief = {
        "schema_version": 1,
        "brief_id": next_brief_id(root / ".engine" / "briefs"),
        "milestone": m["id"],
        "role": args.role,
        "provider_id": binding["provider_id"],
        "target_path": args.target_path,
        "format": args.format,
        "conventions": {"up_axis": "+Y", "forward_axis": "-Z", "handedness": "right", "unit_meters": 1.0,
                        "normal_map_y": args.normal_map_y, "tangent_space": "mikktspace"},
        "color_spaces": color_spaces,
        "budgets": budgets,
        "acceptance": acceptance,
        "lint_cmd": lint_cmd,
    }
    if args.source_project_dir:
        brief["source_project_dir"] = args.source_project_dir
    if args.notes:
        brief["notes"] = args.notes
    errs = schema_errors("asset-request-brief", brief)
    if errs:
        raise CtlError("generated brief fails the asset-request-brief schema", EXIT_USAGE, {"errors": errs})
    brief_rel = f".engine/briefs/{brief['brief_id']}.json"
    write_json(root / brief_rel, brief)
    delegation, commands = delegation_for(binding, brief_rel, args.target_path, args.role, args.format)
    emit({"command": "brief", "brief_path": brief_rel, "brief": brief,
          "provider": {"provider_id": binding["provider_id"], "kind": binding["kind"], "locator": binding["locator"],
                       "priority": binding["priority"], "verified": binding["verified"]},
          "delegation": delegation, "delegation_commands": commands,
          "after_delivery": f"run `{lint_cmd}`; up to 3 re-export rounds, then the procedural_fallback binding",
          "warnings": warnings})
    return EXIT_OK


def cmd_log(args) -> int:
    root = Path(args.root).resolve()
    engine_dir(root)
    if not one_line(args.message):
        raise CtlError("--message must not be empty", EXIT_USAGE)
    name = "engine"
    mpath = root / ".engine" / "milestones.json"
    if mpath.is_file():
        try:
            name = json.loads(mpath.read_text(encoding="utf-8")).get("engine_name") or name
        except ValueError:
            name = "engine"
    milestone = args.milestone or "-"
    append_progress(root, name, milestone, "note", args.message.splitlines())
    emit({"command": "log", "milestone": milestone, "progress": ".engine/progress.md"})
    return EXIT_OK


# ----------------------------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------------------------

def _int_range(low: int, high: int):
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} is not an integer")
        if value < low or (high is not None and value > high):
            raise argparse.ArgumentTypeError(f"{value} outside [{low}, {high if high is not None else 'inf'}]")
        return value
    return parse


def _float_min(low: float):
    def parse(text: str) -> float:
        try:
            value = float(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} is not a number")
        if value != value or value < low or value == float("inf"):
            raise argparse.ArgumentTypeError(f"{text} must be a finite number >= {low}")
        return value
    return parse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="builder_ctl.py",
        description="engine-builder control CLI (exit 0 ok, 1 check failed, 2 usage/contract error, 3 escalate)")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.required = True

    def setup(p, func):
        p.add_argument("--root", default=".", help="target engine repository root (default: .)")
        p.set_defaults(func=func)
        return p

    def text(help_text):
        return {"help": help_text, "description": help_text}

    setup(sub.add_parser("status", **text("table of milestones and the next ready one")), cmd_status)
    setup(sub.add_parser("next", **text("JSON brief for the next ready milestone")), cmd_next)
    setup(sub.add_parser("preflight", **text("contract valid, host probe < 24 h old, git tree clean outside "
                                             ".engine/")), cmd_preflight)
    p = setup(sub.add_parser("start", **text("mark a milestone in_progress and record base_commit = HEAD")),
              cmd_start)
    p.add_argument("--milestone", required=True)
    p = setup(sub.add_parser("record-pass", **text("check evidence, mark done and commit (never --no-verify)")),
              cmd_record_pass)
    p.add_argument("--milestone", required=True)
    p.add_argument("--evidence", help="evidence JSON (default .engine/evidence/<ID>.json)")
    p.add_argument("--message", help="commit message body")
    p.add_argument("--commit-approved", action="store_true",
                   help="the human approved this changeset (required when host commit_policy is ask)")
    p = setup(sub.add_parser("record-fail", **text("stash the attempt, reset to base_commit, count the strike; "
                                                   "strike 3 escalates (exit 3)")), cmd_record_fail)
    p.add_argument("--milestone", required=True)
    p.add_argument("--reason", required=True)
    p = setup(sub.add_parser("brief", **text("write an Asset Request Brief for the provider bound to a "
                                             "capability role")), cmd_brief)
    p.add_argument("--milestone", required=True)
    p.add_argument("--role", required=True, choices=ROLES)
    p.add_argument("--target-path", required=True, help="file under assets/raw/")
    p.add_argument("--format", required=True, choices=FORMATS)
    p.add_argument("--normal-map-y", default="+Y_opengl", choices=["+Y_opengl", "-Y_directx"])
    p.add_argument("--max-triangles", type=_int_range(1, None))
    p.add_argument("--max-bones", type=_int_range(1, 1024), metavar="1-1024")
    p.add_argument("--max-influences", type=int, choices=[4, 8])
    p.add_argument("--resolution", nargs=2, metavar=("W", "H"), type=_int_range(1, 16384))
    p.add_argument("--texel-density", type=_float_min(1.0), help="px per meter (>= 1)")
    p.add_argument("--sample-rate", type=int, choices=[44100, 48000])
    p.add_argument("--channels", type=int, choices=[1, 2])
    p.add_argument("--duration", type=_float_min(0.0), help="seconds (>= 0)")
    p.add_argument("--color-space", action="append", metavar="NAME=srgb|linear", help="override a texture slot")
    p.add_argument("--source-project-dir", help="art_source/<dir>/ project folder the provider may keep")
    p.add_argument("--notes")
    p = setup(sub.add_parser("log", **text("append a note to .engine/progress.md")), cmd_log)
    p.add_argument("--message", required=True)
    p.add_argument("--milestone", help="milestone id (default -)")
    setup(sub.add_parser("validate", **text("schema + semantic validation of every .engine file present")),
          cmd_validate)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except SchemaError as exc:
        print(f"error: schema not supported by the restricted validator: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except CtlError as exc:
        if exc.payload is not None:
            emit({"error": str(exc), **exc.payload})
        print(f"error: {exc}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
