#!/usr/bin/env python3
"""Deterministic .engine/ contract validator and host toolchain probe."""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "assets" / "profile.schema.json"
DEFAULT_LANGUAGES = {"c++", "cpp", "c++20", "c++23", "c++26"}
INACTIVE_CAPS = {"none"}
EXP_FACTOR = {"solo_hobby": 0.5, "indie": 0.8, "veteran": 1.0, "studio": 0.85}

LEGACY_GAPI_FAMILIES: list[tuple[str, re.Pattern[str]]] = [
    ("opengl", re.compile(r"(?<![a-z0-9])(?:opengl(?:[\s._-]*es)?(?:[\s._-]*\d+(?:[._]\d+)*)?(?:[\s._-]*es)?|gles(?:[\s._-]*[23](?:[._]\d+)?)?)(?![a-z0-9])", re.IGNORECASE)),
    ("dx11", re.compile(r"(?<![a-z0-9])(?:dx|d3d|directx|direct3d)[\s._-]*11(?:[._]\d+)*(?![a-z0-9])", re.IGNORECASE)),
    ("webgl", re.compile(r"(?<![a-z0-9])webgl(?:[\s._-]*2)?(?![a-z0-9])", re.IGNORECASE)),
]
LEGACY_GAPI_RE = re.compile(
    r"(?<![a-z0-9])(?:opengl(?:[\s._-]*es)?(?:[\s._-]*\d+(?:[._]\d+)*)?(?:[\s._-]*es)?|gles(?:[\s._-]*[23](?:[._]\d+)?)?|(?:dx|d3d|directx|direct3d)[\s._-]*11(?:[._]\d+)*|webgl(?:[\s._-]*2)?)(?![a-z0-9])",
    re.IGNORECASE,
)
LEGACY_SHADER_RE = re.compile(r"(?<![a-z0-9])glsl(?:[\s._-]*(?:es|\d+))*(?![a-z0-9])", re.IGNORECASE)
LEGACY_PHYSICS_FAMILIES: list[tuple[str, re.Pattern[str]]] = [
    ("bullet", re.compile(r"(?<![a-z0-9])bullet(?:[\s._-]*[23](?:[._]\d+)*)?(?![a-z0-9])", re.IGNORECASE)),
    ("box2d_v2", re.compile(r"(?<![a-z0-9])box2d[\s._-]*v?2(?:[._]\d+)*(?![a-z0-9])", re.IGNORECASE)),
    ("physx3", re.compile(r"(?<![a-z0-9])physx[\s._-]*3(?:[._]\d+)*(?![a-z0-9])", re.IGNORECASE)),
]
LEGACY_PHYSICS_RE = re.compile(
    r"(?<![a-z0-9])(?:bullet(?:[\s._-]*[23](?:[._]\d+)*)?|physx[\s._-]*3(?:[._]\d+)*|box2d[\s._-]*v?2(?:[._]\d+)*)(?![a-z0-9])",
    re.IGNORECASE,
)
LEGACY_SDL2_RE = re.compile(r"(?<![a-z0-9])sdl[\s._-]*2(?:[._]\d+)*(?![a-z0-9])", re.IGNORECASE)

GAPI_PLATFORM_SUPPORT: dict[str, set[str]] = {
    "dx12": {"windows", "console"},
    "d3d12": {"windows", "console"},
    "direct3d12": {"windows", "console"},
    "dx11": {"windows", "console"},
    "d3d11": {"windows", "console"},
    "metal": {"macos", "mobile", "xr"},
    "vulkan": {"windows", "linux", "mobile", "xr"},
    "agc": {"console"},
    "gnm": {"console"},
    "nvn": {"console"},
    "nvn2": {"console"},
    "webgl": {"web"},
    "webgl2": {"web"},
    "opengl": {"windows", "linux", "macos", "mobile"},
    "sdl_renderer": {"windows", "linux", "macos", "mobile", "console", "xr", "web"},
    "sdl_gpu": {"windows", "linux", "macos", "mobile", "xr"},
    "wgpu": {"windows", "linux", "macos", "web", "mobile", "xr"},
    "webgpu": {"windows", "linux", "macos", "web", "mobile"},
}
PROGRAMMABLE_GAPI_TOKENS = {
    "sdl_gpu", "vulkan", "dx12", "d3d12", "direct3d12", "dx11", "d3d11", "direct3d11",
    "metal", "wgpu", "webgpu", "opengl", "gles", "webgl", "webgl2", "agc", "gnm", "nvn", "nvn2",
}
CANONICAL_BACKEND = {
    "dx12": "dx12",
    "d3d12": "dx12",
    "direct3d12": "dx12",
    "dx11": "dx11",
    "d3d11": "dx11",
    "direct3d11": "dx11",
    "opengl": "opengl",
    "vulkan": "vulkan",
    "metal": "metal",
    "wgpu": "wgpu",
    "webgpu": "wgpu",
    "sdl_gpu": "sdl_gpu",
    "sdl_renderer": "sdl_renderer",
}

PROSE_PHRASES = {
    "looks good",
    "look good",
    "manual",
    "manual check",
    "manual test",
    "manual verification",
    "visual inspection",
    "inspect visually",
    "check visually",
    "tbd",
    "todo",
    "none",
    "n/a",
}
SINGLE_TOKEN_RUNNERS = {"pytest", "ctest", "unittest"}
SUBCOMMAND_RUNNERS = {"cargo": "test", "go": "test", "dotnet": "test", "npm": "test", "pnpm": "test", "zig": "build"}
SCRIPT_EXT_RE = re.compile(r"\.(?:py|sh|ps1|bat|cmd|exe|mjs|js)\Z", re.IGNORECASE)
EXEC_NAME_RE = re.compile(r"^[A-Za-z0-9_./\\:+-]+\Z")
QUOTED_EXEC_RE = re.compile(r"^[A-Za-z0-9_ ./\\:+()-]+\Z")
ENGLISH_VERB_OPENERS = {"verify", "check", "ensure", "look", "inspect", "confirm", "validate", "make", "go", "visually"}
PLACEHOLDER_RE = re.compile(r"<[^>\n]{2,}>")

PROBE_TOOLS = [
    ("cmake", ["cmake", "--version"]),
    ("ninja", ["ninja", "--version"]),
    ("clang++", ["clang++", "--version"]),
    ("g++", ["g++", "--version"]),
    ("cl", ["cl"]),
    ("rustc", ["rustc", "--version"]),
    ("cargo", ["cargo", "--version"]),
    ("zig", ["zig", "version"]),
    ("dotnet", ["dotnet", "--version"]),
    ("emcc", ["emcc", "--version"]),
    ("dxc", ["dxc", "--version"]),
    ("slangc", ["slangc", "-v"]),
    ("glslc", ["glslc", "--version"]),
    ("spirv-val", ["spirv-val", "--version"]),
    ("vulkaninfo", ["vulkaninfo", "--summary"]),
    ("naga", ["naga", "--version"]),
    ("shadercross", ["shadercross", "--version"]),
    ("python", [sys.executable, "--version"]),
    ("git", ["git", "--version"]),
]


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant '{token}' is not allowed")


def _load_schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _check_type(value: Any, schema: dict[str, Any], path: str, errors: list[str]) -> None:
    expected = schema.get("type")
    if expected == "object":
        if not isinstance(value, dict):
            errors.append(f"{path}: expected object")
            return
        if schema.get("additionalProperties") is False:
            allowed = set(schema.get("properties", {}))
            extra = sorted(set(value) - allowed)
            if extra:
                errors.append(f"{path}: unexpected field(s) {', '.join(extra)}")
        for req in schema.get("required", []):
            if req not in value:
                errors.append(f"{path}.{req}: missing required field")
        for key, prop_schema in schema.get("properties", {}).items():
            if key in value:
                _check_type(value[key], prop_schema, f"{path}.{key}", errors)
    elif expected == "array":
        if not isinstance(value, list):
            errors.append(f"{path}: expected array")
            return
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: requires at least {schema['minItems']} item(s)")
        if schema.get("uniqueItems") and len(set(value)) != len(value):
            errors.append(f"{path}: items must be unique")
        item_schema = schema.get("items")
        if item_schema:
            for idx, item in enumerate(value):
                _check_type(item, item_schema, f"{path}[{idx}]", errors)
    elif expected == "string":
        if not isinstance(value, str):
            errors.append(f"{path}: expected string")
            return
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: must not be empty")
        if "const" in schema and value != schema["const"]:
            errors.append(f"{path}: must equal '{schema['const']}'")
        if "enum" in schema and value not in schema["enum"]:
            errors.append(f"{path}: invalid value '{value}', expected one of {schema['enum']}")
        if "pattern" in schema and not re.fullmatch(schema["pattern"].lstrip("^").rstrip("$"), value):
            errors.append(f"{path}: '{value}' does not match pattern {schema['pattern']}")
    elif expected == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            errors.append(f"{path}: expected integer")
            return
        if "const" in schema and value != schema["const"]:
            errors.append(f"{path}: must equal {schema['const']}")
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: must be >= {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: must be <= {schema['maximum']}")
    elif expected == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            errors.append(f"{path}: expected finite number")
            return
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: must be >= {schema['minimum']}")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: must be > {schema['exclusiveMinimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: must be <= {schema['maximum']}")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            errors.append(f"{path}: must be < {schema['exclusiveMaximum']}")
    elif expected == "boolean":
        if not isinstance(value, bool):
            errors.append(f"{path}: expected boolean")


def _active_capabilities(caps: dict[str, Any]) -> set[str]:
    active: set[str] = set()
    for key, val in caps.items():
        if isinstance(val, bool):
            if val:
                active.add(key)
        elif isinstance(val, str) and val not in INACTIVE_CAPS:
            active.add(key)
    return active


def estimate_cost_pm(
    caps: dict[str, Any],
    stack: dict[str, Any] | None = None,
    target_platforms: list[str] | None = None,
) -> float:
    """Canonical additive cost estimate matching references/capability-matrix.md."""
    dim = caps["dimension"]
    cost = {"2d": 0.15, "2.5d": 0.7, "3d": 2.0}[dim]
    pipe_cost = {
        "sprite_batch": 0.1,
        "2d_lit": 1.0,
        "forward_plus": 2.5,
        "deferred_pbr": 3.0,
        "gpu_driven_visbuffer": 4.5,
        "custom_renderer": 3.5,
    }
    cost += pipe_cost[caps["rendering_pipeline"]]
    gapi_tokens = _tokenize_stack(stack["graphics_api"]) if stack else set()
    if caps["rendering_pipeline"] == "sprite_batch" and stack and "sdl_renderer" not in gapi_tokens:
        cost += 0.35
    if caps["meshlets"]:
        cost += 2.0
    if caps["virtual_shadow_maps"]:
        cost += 2.5
    cost += {"none": 0.0, "software": 3.5, "hardware": 5.5}[caps["rtgi"]]
    if caps["pbr_materials"]:
        cost += 1.0
    cost += {"none": 0.0, "taa": 0.5, "temporal_neural": 1.25}[caps["upscaling_seam"]]
    if caps["world_scale"] == "open_world":
        cost += 6.0
    elif caps["streaming"]:
        cost += 1.5 if dim in {"2d", "2.5d"} else 2.5
    if caps["large_world_coords"]:
        cost += 1.5
    cost += {"single_thread": 0.0, "worker_pool": 0.5, "fiber_dag": 2.5}[caps["threading"]]
    cost += {"none": 0.0, "aabb_grid": 0.05, "2d_rigid": 0.6, "3d_rigid": 2.0}[caps["physics"]]
    cost += {"none": 0.0, "heightfield": 1.25, "water_and_terrain": 3.0}[caps["water_terrain_seam"]]
    cost += {"none": 0.0, "fixed_step": 0.0, "bit_exact_rollback": 1.5}[caps["determinism"]]
    cost += {"none": 0.0, "coop_relay": 2.0, "client_server": 5.0, "deterministic_rollback": 2.5}[caps["networking"]]
    cost += {"none": 0.0, "basic_mixer": 0.05, "spatial_bus": 1.25}[caps["audio"]]
    cost += {"none": 0.0, "hot_reload_data": 0.05, "embedded_debug_ui": 0.75, "c_abi_external": 4.5}[caps["editor"]]

    if gapi_tokens:
        backends = {CANONICAL_BACKEND[t] for t in gapi_tokens if t in CANONICAL_BACKEND}
        if len(backends) >= 2:
            cost += 2.0
    if target_platforms and "console" in {p.lower() for p in target_platforms}:
        cost += 3.0

    t3_render_pillars = (
        (1 if caps["rendering_pipeline"] == "gpu_driven_visbuffer" else 0)
        + (1 if caps["meshlets"] else 0)
        + (1 if caps["virtual_shadow_maps"] else 0)
        + (1 if caps["rtgi"] != "none" else 0)
    )
    t3_pillars = (
        t3_render_pillars
        + (1 if caps["world_scale"] == "open_world" else 0)
        + (1 if caps["threading"] == "fiber_dag" else 0)
        + (1 if caps["editor"] == "c_abi_external" else 0)
    )
    if t3_pillars >= 4 or (caps["world_scale"] == "open_world" and t3_render_pillars >= 2):
        cost *= 1.35

    return round(cost, 2)


def _tokenize_stack(value: str) -> set[str]:
    norm = re.sub(r"\bsdl[\s-]+gpu\b", "sdl_gpu", value.strip().lower())
    norm = re.sub(r"\bsdl[\s-]+renderer\b", "sdl_renderer", norm)
    norm = re.sub(r"(?<![a-z0-9])(?:directx|direct3d|d3d|dx)[\s._-]*12(?:[._]\d+)*(?![a-z0-9])", "dx12", norm)
    norm = re.sub(r"(?<![a-z0-9])(?:directx|direct3d|d3d|dx)[\s._-]*11(?:[._]\d+)*(?![a-z0-9])", "dx11", norm)
    norm = re.sub(r"(?<![a-z0-9])vulkan(?:[\s._-]*\d+(?:[._]\d+)*)?(?![a-z0-9])", "vulkan", norm)
    norm = re.sub(r"(?<![a-z0-9])metal(?:[\s._-]*\d+(?:[._]\d+)*)?(?![a-z0-9])", "metal", norm)
    norm = re.sub(r"(?<![a-z0-9])webgl(?:[\s._-]*2)?(?![a-z0-9])", "webgl", norm)
    norm = re.sub(
        r"(?<![a-z0-9])(?:opengl(?:[\s._-]*es)?(?:[\s._-]*\d+(?:[._]\d+)*)?(?:[\s._-]*es)?|gles(?:[\s._-]*[23](?:[._]\d+)?)?)(?![a-z0-9])",
        "opengl",
        norm,
    )
    return {tok for tok in re.split(r"[^a-z0-9_]+", norm) if tok}


def _validate_dag_and_layers(
    modules: list[dict[str, Any]], capabilities: dict[str, Any], errors: list[str], tier_anchor: str = ""
) -> None:
    by_name: dict[str, dict[str, Any]] = {}
    for mod in modules:
        name = mod["name"]
        if name in by_name:
            errors.append(f"modules: duplicate module name '{name}'")
        by_name[name] = mod

    layer5_mods = [m["name"] for m in modules if m["layer"] == 5]
    layer6_mods = [m for m in modules if m["layer"] == 6]
    if not any(m["layer"] <= 3 and m["hot_path"] for m in modules):
        errors.append("modules: at least one layer 0..3 simulation or rendering module must set hot_path = true")
    if capabilities.get("editor") == "c_abi_external":
        if not layer5_mods:
            errors.append("editor: c_abi_external requires at least one layer-5 C-ABI boundary module")
        if not layer6_mods:
            errors.append("editor: c_abi_external requires at least one layer-6 external editor module")

    def _norm_mod(mname: str) -> str:
        s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", mname.strip())
        return re.sub(r"[-\s_.]+", "_", s).lower()

    has_l6_to_l5 = False
    for mod in modules:
        name = mod["name"]
        layer = mod["layer"]
        mod_norm = _norm_mod(name)
        if "editor" in mod["owns_capabilities"] and mod_norm in {"runtime_server", "dedicated_server", "server_app"}:
            errors.append(f"editor: dedicated server module '{name}' cannot own 'editor'")
        if capabilities.get("editor") == "embedded_debug_ui" and "editor" in mod["owns_capabilities"]:
            if layer < 4:
                errors.append(
                    f"editor: embedded_debug_ui owned by '{name}' (layer {layer}) must sit at layer >= 4, never layers 0..3"
                )
            elif tier_anchor in {"T2_modern_3d_aa", "T3_2027_3d_aaa"} and (mod_norm != "editor_app" or layer != 4):
                errors.append(
                    f"editor: '{tier_anchor}' embedded_debug_ui must isolate 'editor' in a dedicated Layer-4 'editor_app' target, not '{name}' (layer {layer})"
                )
        if capabilities.get("editor") == "c_abi_external" and "editor" in mod["owns_capabilities"] and layer < 5:
            errors.append(
                f"editor: c_abi_external owned by '{name}' (layer {layer}) must sit at layer >= 5, never layers 0..4"
            )
        for dep in mod["depends_on"]:
            if dep == name:
                errors.append(f"modules.{name}: self-dependency forms a cycle")
                continue
            if dep not in by_name:
                errors.append(f"modules.{name}: unknown dependency '{dep}'")
                continue
            dep_layer = by_name[dep]["layer"]
            if dep_layer > layer:
                errors.append(
                    f"modules.{name} (layer {layer}) cannot depend upward on '{dep}' (layer {dep_layer})"
                )
            if (
                tier_anchor in {"T2_modern_3d_aa", "T3_2027_3d_aaa"}
                and capabilities.get("editor") == "embedded_debug_ui"
                and layer == 4
                and mod_norm != "editor_app"
                and _norm_mod(dep) == "editor_app"
            ):
                errors.append(
                    f"editor: Layer-4 non-editor module '{name}' cannot depend on '{dep}'"
                )
        if layer == 6 and capabilities.get("editor") == "c_abi_external":
            if not mod["depends_on"]:
                errors.append(f"editor module '{name}' (layer 6) must depend on a layer-5 C-ABI module")
            for dep in mod["depends_on"]:
                if dep in by_name:
                    if by_name[dep]["layer"] == 5:
                        has_l6_to_l5 = True
                    elif by_name[dep]["layer"] < 5:
                        errors.append(
                            f"editor module '{name}' (layer 6) must depend only on layer-5 C-ABI bridge (or another layer-6 editor module), not '{dep}' (layer {by_name[dep]['layer']})"
                        )
    if capabilities.get("editor") == "c_abi_external" and layer6_mods and layer5_mods and not has_l6_to_l5:
        errors.append("editor: at least one layer-6 module must depend on a layer-5 C-ABI bridge")

    state: dict[str, int] = {}

    def dfs(node: str, trail: list[str]) -> None:
        state[node] = 1
        for dep in by_name[node]["depends_on"]:
            if dep not in by_name or dep == node:
                continue
            if state.get(dep) == 1:
                cycle = " -> ".join(trail[trail.index(dep):] + [dep]) if dep in trail else f"{node} -> {dep}"
                errors.append(f"modules: dependency cycle detected ({cycle})")
            elif state.get(dep, 0) == 0:
                dfs(dep, trail + [dep])
        state[node] = 2

    for name in by_name:
        if state.get(name, 0) == 0:
            dfs(name, [name])


def _validate_contradictions(profile: dict[str, Any], errors: list[str]) -> None:
    caps = profile["capabilities"]
    budgets = profile["budgets"]
    stack = profile["stack"]
    platforms = {p.lower() for p in profile["target_platforms"]}
    gapi_tokens = _tokenize_stack(stack["graphics_api"])
    shader_lang = stack["shader_language"].strip().lower()

    if "sdl_renderer" in gapi_tokens:
        if caps["dimension"] == "3d" or caps["rendering_pipeline"] != "sprite_batch":
            errors.append("contradiction: sdl_renderer supports only 2d/2.5d sprite_batch pipelines (use sdl_gpu for 2d_lit or 3d)")
        if shader_lang != "none":
            errors.append("contradiction: sdl_renderer is shaderless and requires stack.shader_language = 'none'")
        if (
            caps["pbr_materials"]
            or caps["meshlets"]
            or caps["virtual_shadow_maps"]
            or caps["rtgi"] != "none"
            or caps["upscaling_seam"] != "none"
            or caps["water_terrain_seam"] != "none"
        ):
            errors.append("contradiction: sdl_renderer cannot enable PBR, meshlets, VSM, RTGI, upscaling, or terrain/water shaders")
    if shader_lang == "none":
        if "sdl_gpu" in gapi_tokens or (gapi_tokens & PROGRAMMABLE_GAPI_TOKENS):
            errors.append(
                f"contradiction: programmable graphics_api '{stack['graphics_api']}' requires compiled shaders (shader_language != 'none'); use sdl_renderer for shaderless 2D"
            )
        elif caps["rendering_pipeline"] == "2d_lit":
            errors.append("contradiction: 2d_lit rendering requires custom shaders (shader_language != 'none')")
        elif caps["dimension"] == "3d" or (
            caps["dimension"] == "2.5d" and caps["rendering_pipeline"] in {"forward_plus", "deferred_pbr", "custom_renderer"}
        ):
            errors.append(f"contradiction: {caps['dimension']} '{caps['rendering_pipeline']}' pipeline requires shader_language != 'none'")
    has_modern_native_gapi = bool(gapi_tokens & {"vulkan", "dx12", "metal", "agc", "gnm", "nvn", "nvn2"})
    prog_gapi = gapi_tokens & PROGRAMMABLE_GAPI_TOKENS
    if shader_lang == "wgsl" and not (gapi_tokens & {"wgpu", "webgpu"}):
        errors.append(f"contradiction: shader_language 'wgsl' requires 'wgpu' or 'webgpu' in graphics_api (got '{stack['graphics_api']}')")
    if shader_lang == "hlsl" and (
        (prog_gapi and prog_gapi <= {"webgpu", "metal", "webgl", "webgl2"})
        or (bool(gapi_tokens & {"wgpu", "webgpu"}) and "web" in platforms)
    ):
        errors.append(
            f"contradiction: standalone shader_language 'hlsl' is incompatible with graphics_api '{stack['graphics_api']}' / platforms (use wgsl or slang)"
        )

    if (
        "sdl_gpu" in gapi_tokens
        or ("webgpu" in gapi_tokens and (not has_modern_native_gapi or "web" in platforms))
        or ("wgpu" in gapi_tokens and "web" in platforms)
        or ("dx11" in gapi_tokens and not has_modern_native_gapi)
        or ("webgl" in gapi_tokens and (not has_modern_native_gapi or "web" in platforms))
        or ("opengl" in gapi_tokens and not has_modern_native_gapi)
    ) and (caps["meshlets"] or caps["rtgi"] == "hardware" or caps["rendering_pipeline"] == "gpu_driven_visbuffer"):
        errors.append(
            f"contradiction: graphics_api '{stack['graphics_api']}' does not support gpu_driven_visbuffer, meshlets, or hardware RTGI"
        )

    if caps["dimension"] == "2d":
        if caps["rendering_pipeline"] in {"forward_plus", "deferred_pbr", "gpu_driven_visbuffer"}:
            errors.append(f"contradiction: 2d dimension incompatible with '{caps['rendering_pipeline']}' pipeline")
        if caps["meshlets"]:
            errors.append("contradiction: 2d dimension cannot enable 3d meshlets")
        if caps["virtual_shadow_maps"]:
            errors.append("contradiction: 2d dimension cannot enable 3d virtual_shadow_maps")
        if caps["rtgi"] != "none":
            errors.append("contradiction: 2d dimension cannot require 3d rtgi")
        if caps["pbr_materials"]:
            errors.append("contradiction: 2d dimension cannot enable 3d pbr_materials")
        if caps["water_terrain_seam"] != "none":
            errors.append(f"contradiction: 2d dimension incompatible with water_terrain_seam '{caps['water_terrain_seam']}'")
        if caps["physics"] == "3d_rigid":
            errors.append("contradiction: 2d dimension incompatible with 3d_rigid physics")
        if caps["upscaling_seam"] != "none":
            errors.append(f"contradiction: 2d dimension incompatible with 3d upscaling_seam '{caps['upscaling_seam']}'")
        if (caps["rendering_pipeline"] == "2d_lit" or "sdl_renderer" not in gapi_tokens) and budgets["vram_mb"] <= 0:
            errors.append("budgets.vram_mb: 2d GPU/2d_lit rendering requires positive VRAM budget")

    if caps["dimension"] == "2.5d":
        if caps["rendering_pipeline"] == "gpu_driven_visbuffer":
            errors.append("contradiction: 2.5d dimension incompatible with gpu_driven_visbuffer")
        if caps["meshlets"]:
            errors.append("contradiction: 2.5d dimension cannot enable 3d meshlets")
        if caps["rtgi"] == "hardware":
            errors.append("contradiction: 2.5d dimension cannot enable hardware rtgi")
        if caps["rendering_pipeline"] in {"sprite_batch", "2d_lit"}:
            if (
                caps["pbr_materials"]
                or caps["upscaling_seam"] != "none"
                or caps["water_terrain_seam"] == "water_and_terrain"
                or caps["virtual_shadow_maps"]
                or caps["rtgi"] != "none"
            ):
                errors.append(
                    f"contradiction: 2.5d '{caps['rendering_pipeline']}' cannot enable pbr_materials, upscaling, virtual_shadow_maps, rtgi, or water_and_terrain without forward_plus/deferred_pbr"
                )
        if ("sdl_renderer" not in gapi_tokens or caps["rendering_pipeline"] != "sprite_batch") and budgets["vram_mb"] <= 0:
            errors.append("budgets.vram_mb: 2.5d rendering requires positive VRAM budget")

    if caps["dimension"] == "3d":
        if caps["rendering_pipeline"] in {"sprite_batch", "2d_lit"}:
            errors.append(f"contradiction: 3d dimension incompatible with 2d '{caps['rendering_pipeline']}' pipeline")
        if caps["physics"] == "2d_rigid":
            errors.append("contradiction: 3d dimension incompatible with 2d_rigid physics")
        if budgets["vram_mb"] <= 0:
            errors.append("budgets.vram_mb: 3d rendering requires positive VRAM budget")

    if caps["meshlets"] and caps["rendering_pipeline"] not in {"gpu_driven_visbuffer", "deferred_pbr", "custom_renderer"}:
        errors.append(f"contradiction: meshlets incompatible with rendering_pipeline '{caps['rendering_pipeline']}'")

    if caps["streaming"] and budgets["streaming_io_mb_s"] <= 0:
        errors.append("contradiction: streaming = true requires budgets.streaming_io_mb_s > 0")

    if caps["streaming"] and caps["world_scale"] == "single_screen":
        errors.append("contradiction: streaming = true incompatible with world_scale = 'single_screen'")

    if caps["world_scale"] == "open_world":
        if not caps["streaming"]:
            errors.append("contradiction: open_world requires capabilities.streaming = true")
        if not caps["large_world_coords"]:
            errors.append("contradiction: open_world requires capabilities.large_world_coords = true")
        if budgets["vram_mb"] <= 0:
            errors.append("contradiction: open_world requires budgets.vram_mb > 0")

    if caps["threading"] == "single_thread" and caps["streaming"]:
        errors.append("contradiction: single_thread incompatible with async streaming")

    known_gapi_tokens = [tok for tok in gapi_tokens if tok in GAPI_PLATFORM_SUPPORT]
    if known_gapi_tokens:
        covered_platforms: set[str] = set()
        for tok in known_gapi_tokens:
            covered_platforms |= GAPI_PLATFORM_SUPPORT[tok]
        unsupported = sorted(platforms - covered_platforms)
        if unsupported:
            errors.append(
                f"contradiction: graphics_api '{stack['graphics_api']}' does not support target platform(s): {', '.join(unsupported)}"
            )

    if caps["physics"] != "none" and stack["physics"].strip().lower() == "none":
        errors.append(f"contradiction: capabilities.physics '{caps['physics']}' conflicts with stack.physics 'none'")
    norm_phys = re.sub(r"(?<![a-z0-9])box2d(?:[\s._-]*v?\d+(?:[._]\d+)*)?(?![a-z0-9])", "box2d", stack["physics"].strip().lower())
    norm_phys = re.sub(r"(?<![a-z0-9])physx(?:[\s._-]*\d+(?:[._]\d+)*)?(?![a-z0-9])", "physx", norm_phys)
    norm_phys = re.sub(r"(?<![a-z0-9])bullet(?:[\s._-]*[23](?:[._]\d+)*)?(?![a-z0-9])", "bullet", norm_phys)
    phys_toks = {tok for tok in re.split(r"[^a-z0-9_]+", norm_phys) if tok}
    if caps["physics"] == "3d_rigid" and (phys_toks & {"box2d", "custom_aabb"}) and not (phys_toks & {"jolt", "physx", "bullet", "rapier"}):
        errors.append(f"contradiction: capabilities.physics '3d_rigid' conflicts with 2D physics library '{stack['physics']}'")
    if caps["physics"] == "2d_rigid" and (phys_toks & {"jolt", "physx", "bullet", "custom_aabb"}) and not (phys_toks & {"box2d", "rapier"}):
        errors.append(f"contradiction: capabilities.physics '2d_rigid' conflicts with physics library '{stack['physics']}'")
    if caps["physics"] == "aabb_grid" and (phys_toks & {"box2d", "jolt", "physx", "bullet", "rapier"}) and not (phys_toks & {"custom_aabb", "aabb"}):
        errors.append(f"contradiction: capabilities.physics 'aabb_grid' conflicts with rigid-body library '{stack['physics']}'")
    if caps["audio"] != "none" and stack["audio"].strip().lower() == "none":
        errors.append(f"contradiction: capabilities.audio '{caps['audio']}' conflicts with stack.audio 'none'")
    if caps["editor"] != "none" and stack["editor_strategy"].strip().lower() == "none":
        errors.append(f"contradiction: capabilities.editor '{caps['editor']}' conflicts with stack.editor_strategy 'none'")
    ed_strat_low = stack["editor_strategy"].strip().lower()
    if caps["editor"] == "c_abi_external" and "imgui" in ed_strat_low and not any(
        k in ed_strat_low for k in ("abi", "out_of_process", "ipc", "c#", "csharp", "avalonia", "wpf", "qt", "electron", "web")
    ):
        errors.append(
            f"contradiction: capabilities.editor 'c_abi_external' conflicts with imgui-only stack.editor_strategy '{stack['editor_strategy']}'"
        )

    if (caps["physics"] != "none" or caps["networking"] != "none") and caps["determinism"] == "none":
        errors.append("contradiction: simulation with physics or networking requires fixed_step or bit_exact_rollback determinism")

    if caps["networking"] == "deterministic_rollback" and caps["determinism"] != "bit_exact_rollback":
        errors.append("contradiction: deterministic_rollback networking requires determinism = 'bit_exact_rollback'")


def _has_valid_exit_ramp(text: str) -> bool:
    stripped_comments = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    match = re.search(r"(?im)^##\s+Exit\s+Ramp\s*$", stripped_comments)
    if not match:
        return False
    after = stripped_comments[match.end():]
    next_heading = re.search(r"(?m)^##\s+", after)
    body = (after[:next_heading.start()] if next_heading else after).strip()
    if not body:
        return False
    non_placeholder = re.sub(r"<[^>\n]+>", "", body)
    meaningful = re.sub(r"(?m)^[-*]?\s*\*\*[^*]+\*\*:?\s*", "", non_placeholder).strip()
    return len(meaningful) >= 12


def _is_runnable_gate(gate: str) -> bool:
    s = gate.strip()
    if not s or s.lower() in PROSE_PHRASES:
        return False
    if re.search(r"(?:^|\s)(?:&&|\|\||[;|><])(?:\s|$)", s):
        return False
    try:
        tokens = shlex.split(s, posix=os.name != "nt")
    except ValueError:
        return False
    if not tokens:
        return False
    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
        return False
    if any(tok in {"&&", "||", ";", "|", ">", ">>", "<"} or tok.startswith((">", "<", "|")) for tok in tokens):
        return False

    was_quoted = s.startswith(('"', "'"))
    cmd = tokens[0]
    if len(cmd) >= 2 and cmd[0] == cmd[-1] and cmd[0] in {"\"", "'"}:
        cmd = cmd[1:-1]
    cmd_base = Path(cmd).name.lower()
    if cmd_base in ENGLISH_VERB_OPENERS:
        if not (cmd_base == "go" and len(tokens) >= 2 and tokens[1].lower() == "test"):
            return False

    if not (QUOTED_EXEC_RE if was_quoted else EXEC_NAME_RE).fullmatch(cmd):
        return False

    if len(tokens) == 1:
        return (
            cmd_base in SINGLE_TOKEN_RUNNERS
            or "/" in cmd
            or "\\" in cmd
            or bool(SCRIPT_EXT_RE.search(cmd))
        )

    sub = tokens[1].lower()
    if cmd_base in SUBCOMMAND_RUNNERS and sub == SUBCOMMAND_RUNNERS[cmd_base]:
        return True
    if cmd_base in {"make", "ninja"} and sub in {"test", "check", "verify"}:
        return True

    args = tokens[1:]
    return any(
        a.startswith("-")
        or "=" in a
        or "/" in a
        or "\\" in a
        or "::" in a
        or bool(SCRIPT_EXT_RE.search(a))
        for a in args
    )


def _validate_coverage_feasibility_and_docs(
    engine_dir: Path, profile: dict[str, Any], errors: list[str]
) -> None:
    for doc in ("architecture.md", "roadmap.md"):
        doc_path = engine_dir / doc
        if not doc_path.is_file():
            errors.append(f"missing required document '{doc}'")
            continue
        cleaned = re.sub(r"<!--.*?-->", "", doc_path.read_text(encoding="utf-8"), flags=re.DOTALL).strip()
        if len(cleaned) < 20:
            errors.append(f"empty or placeholder required document '{doc}'")

    active = _active_capabilities(profile["capabilities"])
    owned: set[str] = set()
    for mod in profile["modules"]:
        for cap in mod["owns_capabilities"]:
            if cap not in profile["capabilities"]:
                errors.append(f"modules.{mod['name']}: unknown capability '{cap}'")
            owned.add(cap)

    delivered: set[str] = set()
    seen_ms: set[str] = set()
    for ms in profile["milestones"]:
        ms_id = ms["id"]
        if ms_id in seen_ms:
            errors.append(f"milestones: duplicate milestone id '{ms_id}'")
        seen_ms.add(ms_id)
        for cap in ms["delivers_capabilities"]:
            if cap not in profile["capabilities"]:
                errors.append(f"milestones.{ms_id}: unknown capability '{cap}'")
            delivered.add(cap)
        overlap = sorted(set(ms["delivers_capabilities"]) & set(ms["non_goals"]))
        if overlap:
            errors.append(f"milestones.{ms_id}: overlaps between delivers_capabilities and non_goals: {', '.join(overlap)}")
        for gate in ms["headless_gates"]:
            if not _is_runnable_gate(gate):
                errors.append(
                    f"milestones.{ms_id}: headless gate '{gate}' is not a runnable command or automated check"
                )

    for cap in sorted(active - owned):
        errors.append(f"coverage: active capability '{cap}' is not owned by any module")
    for cap in sorted(active - delivered):
        errors.append(f"coverage: active capability '{cap}' is not delivered by any milestone")

    root_resolved = engine_dir.resolve()
    adr_by_id: dict[str, dict[str, Any]] = {}
    accepted_adr_texts: list[tuple[str, str]] = []
    for adr in profile["adrs"]:
        adr_id = adr["id"]
        if adr_id in adr_by_id:
            errors.append(f"adrs: duplicate ADR id '{adr_id}'")
        adr_by_id[adr_id] = adr
        adr_path = (engine_dir / adr["file"]).resolve()
        if not adr_path.is_relative_to(root_resolved):
            errors.append(f"adrs.{adr_id}: path traversal outside .engine/ rejected ('{adr['file']}')")
            continue
        if not adr_path.is_file():
            errors.append(f"adrs.{adr_id}: missing ADR file '{adr['file']}'")
            continue
        adr_text = adr_path.read_text(encoding="utf-8")
        if not _has_valid_exit_ramp(adr_text):
            errors.append(f"adrs.{adr_id}: '{adr['file']}' must define a concrete non-empty '## Exit Ramp' section")
        elif adr["status"] == "accepted":
            cleaned_adr = re.sub(r"<!--.*?-->", "", adr_text, flags=re.DOTALL)
            cleaned_adr = re.sub(r"(?ims)^##\s+Alternatives Considered\b.*?(?=^##\s+|\Z)", "", cleaned_adr)
            accepted_adr_texts.append((adr["topic"], cleaned_adr))

    accepted_topics = {topic for topic, _ in accepted_adr_texts}
    lang = profile["stack"]["language"].strip().lower()
    if lang not in DEFAULT_LANGUAGES and "stack" not in accepted_topics:
        errors.append(
            f"stack.language '{profile['stack']['language']}' diverges from default C++20/23/26 and requires an accepted ADR with topic 'stack'"
        )
    if profile["capabilities"]["rendering_pipeline"] == "custom_renderer" and not (accepted_topics & {"rendering", "stack"}):
        errors.append("capabilities.rendering_pipeline 'custom_renderer' requires an accepted ADR with topic 'rendering' or 'stack'")
    if profile["capabilities"]["dimension"] == "2.5d" and (
        profile["capabilities"]["virtual_shadow_maps"] or profile["capabilities"]["rtgi"] == "software"
    ) and "rendering" not in accepted_topics:
        errors.append("2.5d virtual_shadow_maps or software rtgi requires an accepted ADR with topic 'rendering'")
    if (
        profile["capabilities"]["determinism"] == "bit_exact_rollback"
        and profile["capabilities"]["physics"] in {"2d_rigid", "3d_rigid"}
        and not (accepted_topics & {"physics", "architecture"})
    ):
        errors.append("combining rigid-body physics with bit_exact_rollback requires an accepted ADR ('physics' or 'architecture')")

    def _has_legacy_adr(dedicated_topics: set[str], pattern: re.Pattern[str]) -> bool:
        allowed_topics = dedicated_topics | {"stack"}
        return any(topic in allowed_topics and bool(pattern.search(text)) for topic, text in accepted_adr_texts)

    # Family-specific legacy training-data trap gates (one OpenGL ADR must NOT unlock DX11!)
    for fam_name, fam_re in LEGACY_GAPI_FAMILIES:
        if fam_re.search(profile["stack"]["graphics_api"]) and not _has_legacy_adr({"rendering"}, fam_re):
            errors.append(
                f"legacy stack.graphics_api '{profile['stack']['graphics_api']}' ({fam_name}) requires an accepted 'rendering' (or legacy-specific 'stack') ADR justifying '{fam_name}'"
            )
    if LEGACY_SHADER_RE.search(profile["stack"]["shader_language"]) and not _has_legacy_adr({"rendering"}, LEGACY_SHADER_RE):
        errors.append(
            f"legacy stack.shader_language '{profile['stack']['shader_language']}' requires an accepted 'rendering' (or legacy-specific 'stack') ADR justifying legacy choice"
        )
    for fam_name, fam_re in LEGACY_PHYSICS_FAMILIES:
        if fam_re.search(profile["stack"]["physics"]) and not _has_legacy_adr({"physics"}, fam_re):
            errors.append(
                f"legacy stack.physics '{profile['stack']['physics']}' ({fam_name}) requires an accepted 'physics' (or legacy-specific 'stack') ADR justifying '{fam_name}'"
            )
    if LEGACY_SDL2_RE.search(profile["stack"]["windowing"]) and not _has_legacy_adr({"architecture"}, LEGACY_SDL2_RE):
        errors.append(
            f"legacy stack.windowing '{profile['stack']['windowing']}' requires an accepted 'architecture' (or legacy-specific 'stack') ADR justifying SDL2 over SDL3"
        )

    feas = profile.get("feasibility")
    scope_adr_ok = False
    if feas and feas.get("verdict") == "acknowledged_risk":
        scope_adr = feas.get("scope_adr")
        if not scope_adr or scope_adr not in adr_by_id:
            errors.append("feasibility: verdict 'acknowledged_risk' requires an existing scope_adr in adrs")
        elif adr_by_id[scope_adr]["status"] != "accepted":
            errors.append(f"feasibility.scope_adr '{scope_adr}' must have status 'accepted'")
        elif adr_by_id[scope_adr]["topic"] != "scope":
            errors.append(f"feasibility.scope_adr '{scope_adr}' must have topic 'scope'")
        else:
            scope_adr_ok = True

    team = profile["team"]
    effective_pm = team["size"] * team["timeline_months"] * EXP_FACTOR[team["experience"]]
    cost_pm = estimate_cost_pm(profile["capabilities"], profile["stack"], profile["target_platforms"])
    if profile["goal_lens"] == "ship_game" and cost_pm > 0.50 * effective_pm and not scope_adr_ok:
        errors.append(
            f"feasibility: estimated engine cost (~{cost_pm} pm) exceeds 50% of ship_game capacity "
            f"({effective_pm:.1f} pm); prune capabilities or record an accepted 'scope' scope_adr"
        )
    elif profile["goal_lens"] == "engine_rd" and cost_pm > 1.50 * effective_pm and not scope_adr_ok:
        errors.append(
            f"feasibility: estimated R&D slice cost (~{cost_pm} pm) exceeds 150% of engine_rd capacity "
            f"({effective_pm:.1f} pm); prioritize fewer colliding slices or record an accepted 'scope' scope_adr"
        )


def validate_engine_dir(engine_dir: Path) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if not engine_dir.is_dir():
        return False, [f"directory not found: {engine_dir}"]

    profile_path = engine_dir / "profile.json"
    if not profile_path.is_file():
        return False, [f"missing profile.json in {engine_dir}"]

    try:
        profile = json.loads(profile_path.read_text(encoding="utf-8"), parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        return False, [f"profile.json invalid JSON: {exc}"]

    schema = _load_schema()
    _check_type(profile, schema, "profile", errors)
    if errors:
        return False, errors

    _validate_dag_and_layers(profile["modules"], profile["capabilities"], errors, profile.get("tier_anchor", ""))
    _validate_contradictions(profile, errors)
    _validate_coverage_feasibility_and_docs(engine_dir, profile, errors)
    return len(errors) == 0, errors


def _extract_version(name: str, text: str) -> str | None:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if name == "vulkaninfo":
        for line in lines:
            if line.lower().startswith("vulkan instance version:"):
                return line[:160]
    for line in lines:
        if not set(line) <= {"=", "-", "*", " "} and line.upper() != "VULKANINFO":
            return line[:160]
    return None


def _find_msvc_cl() -> str | None:
    exe = shutil.which("cl")
    if exe:
        return exe
    if platform.system() != "Windows":
        return None
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if not base:
            continue
        vswhere = Path(base) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
        if vswhere.is_file():
            try:
                proc = subprocess.run(
                    [str(vswhere), "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                    capture_output=True, text=True, timeout=3, check=False,
                )
                inst = proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else ""
                if inst:
                    cands = sorted(
                        (Path(inst) / "VC" / "Tools" / "MSVC").glob("*/bin/Hostx64/x64/cl.exe"),
                        key=lambda p: tuple(int(x) for x in p.parts[-5].split(".") if x.isdigit()),
                        reverse=True,
                    )
                    if cands:
                        return str(cands[0])
            except (OSError, subprocess.TimeoutExpired, IndexError):
                pass
    return None


def probe_host() -> dict[str, Any]:
    tools: dict[str, dict[str, Any]] = {}
    for name, cmd in PROBE_TOOLS:
        exe = cmd[0] if os.path.isabs(cmd[0]) else (_find_msvc_cl() if name == "cl" else shutil.which(cmd[0]))
        if not exe:
            tools[name] = {"found": False, "path": None, "version": None}
            continue
        version = None
        try:
            proc = subprocess.run(
                [exe, *cmd[1:]],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            version = (_extract_version(name, proc.stderr) or _extract_version(name, proc.stdout)) if name == "cl" else (_extract_version(name, proc.stdout) or _extract_version(name, proc.stderr))
        except (OSError, subprocess.TimeoutExpired):
            version = None
        tools[name] = {"found": True, "path": exe, "version": version}

    return {
        "platform": platform.system(),
        "release": platform.release(),
        "arch": platform.machine(),
        "cpu_count": os.cpu_count(),
        "tools": tools,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate an .engine/ contract or probe host toolchains.")
    parser.add_argument("engine_dir", nargs="?", help="Path to the target .engine directory")
    parser.add_argument("--probe-host", action="store_true", help="Probe installed compilers/SDKs/shader tools as JSON")
    parser.add_argument("--json", action="store_true", help="Emit validation result as JSON")
    args = parser.parse_args(argv)

    if args.probe_host:
        print(json.dumps(probe_host(), indent=2))
        return 0

    if not args.engine_dir:
        parser.error("Provide <engine_dir> or --probe-host")

    valid, errors = validate_engine_dir(Path(args.engine_dir))
    if args.json:
        print(json.dumps({"valid": valid, "errors": errors}, indent=2))
    elif valid:
        print(f"OK: {args.engine_dir} passes all contract checks.")
    else:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
    return 0 if valid else 1


if __name__ == "__main__":
    sys.exit(main())
