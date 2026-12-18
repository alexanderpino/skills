#!/usr/bin/env python3
"""Profile-aware milestone verification, layer boundary guard, shader hygiene, and gate runner."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

SOURCE_EXTS = {".c", ".cc", ".cpp", ".cxx", ".cppm", ".ixx", ".h", ".hh", ".hpp", ".hxx", ".inl", ".rs", ".zig", ".cs"}
CPP_EXTS = {".c", ".cc", ".cpp", ".cxx", ".cppm", ".ixx", ".h", ".hh", ".hpp", ".hxx", ".inl"}
HEADER_EXTS = {".h", ".hh", ".hpp", ".hxx"}
SHADER_EXTS = {".hlsl", ".hlsli", ".slang", ".slangh", ".wgsl", ".glsl", ".vert", ".frag", ".comp"}
RAW_GLSL_EXTS = {".glsl", ".vert", ".frag", ".comp"}
SKIP_SUBDIRS = {
    "third_party", "vendor", "external", "tests", "test",
    "obj", "bin", "target", "build", "zig-out", ".zig-cache", ".git",
}

CPP_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*([<"])([^>"]+)[>"]')
CPP_MODULE_IMPORT_RE = re.compile(r"^\s*(?:export\s+)?import\s+([A-Za-z_][A-Za-z0-9_.:]*)\s*;")
IMGUI_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*[<"](?:[^">]*/)?(?:imgui[^">]*|implot[^">]*)[>"]', re.IGNORECASE)
RUST_USE_START_RE = re.compile(r"^\s*(?:#\[[^\]]*\]\s*)*(?:pub(?:\s*\([^)]+\))?\s+)?use\s+(.+)$")
RUST_MOD_RE = re.compile(r"^\s*(?:#\[[^\]]*\]\s*)*(?:pub(?:\s*\([^)]+\))?\s+)?mod\s+([A-Za-z_][A-Za-z0-9_]*)\s*;")
RUST_INLINE_FQN_RE = re.compile(r"\b((?:(?:crate|super|self)::)+)?([A-Za-z_][A-Za-z0-9_]*(?:::[A-Za-z_][A-Za-z0-9_]*)+)")
RUST_STD_ROOTS = {"std", "alloc"}
RUST_STD_CORE_SUBMODS = {
    "alloc", "any", "arch", "array", "ascii", "borrow", "cell", "char", "clone", "cmp",
    "convert", "default", "error", "f32", "f64", "ffi", "fmt", "future", "hash", "hint",
    "intrinsics", "iter", "marker", "mem", "net", "num", "ops", "option", "os", "panic",
    "pin", "prelude", "primitive", "ptr", "result", "slice", "str", "sync", "task", "time",
}
ZIG_IMPORT_RE = re.compile(r'@import\(\s*"([^"]+)"\s*\)')
CSHARP_USING_RE = re.compile(
    r"^\s*(?:global\s+)?using\s+(?:static\s+)?(?:[A-Za-z_][A-Za-z0-9_]*\s*=\s*)?(?:global::)?([A-Za-z_][A-Za-z0-9_.]*)\s*;"
)
CSHARP_INLINE_FQN_RE = re.compile(r"(?<!\.)\b(?:global::)?([A-Z][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_.]*)")
STD_CSHARP_ROOTS = {"system", "microsoft", "unityengine", "godot"}

VK_ATTR_RE = re.compile(r"\[\[\s*vk::[^\]]+\]\]")
PP_DIRECTIVE_RE = re.compile(r"^\s*#\s*(if|ifdef|ifndef|elif|else|endif)\b(.*)$")
SPIRV_IDENT_RE = re.compile(r"\b__spirv__\b")

HOT_PATH_TRAPS = [
    ("std::shared_ptr", re.compile(r"\bstd::(?:shared_ptr|make_shared)\b"), "heap-allocated refcounting prohibited on hot_path=true module"),
    ("std::mutex", re.compile(r"\bstd::(?:recursive_)?mutex\b"), "blocking mutex lock prohibited on hot_path=true module"),
    ("malloc_realloc", re.compile(r"\b(?:malloc|calloc|realloc)\s*\("), "general heap allocation prohibited on hot_path=true module"),
]
CPP_HOT_PATH_TRAPS = [
    ("cpp_exceptions", re.compile(r"\bthrow\b"), "C++ exception throwing prohibited on hot_path=true module"),
    ("std::make_unique", re.compile(r"\bstd::make_unique\b"), "heap unique_ptr allocation prohibited on hot_path=true module"),
    ("std::map_set", re.compile(r"\bstd::(?:map|set|multimap|multiset)\b"), "tree-node std::map/set allocates per node on hot_path=true module"),
    ("std::unordered_map", re.compile(r"\bstd::unordered_(?:multi)?(?:map|set)\b"), "node-based unordered container prohibited on hot_path=true module (breaks determinism/cache)"),
    ("std::shared_mutex", re.compile(r"\bstd::(?:shared_mutex|unique_lock|lock_guard|scoped_lock|condition_variable)\b"), "blocking mutex/lock guard prohibited on hot_path=true module"),
    ("std::function", re.compile(r"\bstd::(?:function|move_only_function|any)\b"), "type-erased std::function/any/move_only_function may heap-allocate on hot_path=true module"),
    ("raw_new", re.compile(r"(?<!operator)\bnew\s+(?!\()[A-Za-z_:]"), "unbounded heap 'new' prohibited on hot_path=true module (placement new(...) allowed)"),
]
FIBER_TLS_TRAP_RE = re.compile(r"\b(?:thread_local|_Thread_local|__thread)\b|__declspec\s*\(\s*thread\s*\)")
RUST_HOT_PATH_TRAPS = [
    ("rust_arc_box", re.compile(r"\b(?:Arc|Rc|Box)::(?:new|new_uninit|try_new)\s*\("), "heap Arc/Rc/Box allocation prohibited on hot_path=true module"),
    ("rust_mutex", re.compile(r"\b(?:Mutex|RwLock)::new\s*\(|\.(?:lock|try_lock)\s*\("), "blocking lock operation prohibited on hot_path=true module"),
]
RUST_RWLOCK_ACCESS_RE = re.compile(r"\.(?:read|write)\s*\(")
ZIG_HOT_PATH_TRAPS = [
    ("zig_heap_alloc", re.compile(r"\bstd\.heap\.(?:GeneralPurposeAllocator|DebugAllocator|page_allocator|c_allocator|smp_allocator|raw_c_allocator|wasm_allocator)\b"), "general/OS heap allocator prohibited on hot_path=true module"),
    ("zig_lock", re.compile(r"\bstd\.Thread\.(?:Mutex|RwLock)\b|\.(?:lock|tryLock|lockShared|tryLockShared)\s*\("), "blocking mutex/rwlock prohibited on hot_path=true module"),
]
CSHARP_HOT_PATH_TRAPS = [
    ("csharp_lock", re.compile(r"\block\s*\("), "blocking lock prohibited on hot_path=true module"),
    ("csharp_linq", re.compile(r"\busing\s+System\.Linq\s*;"), "allocating System.Linq query prohibited on hot_path=true module"),
]
COLD_PATH_STEM_RE = re.compile(r"(?:^|_)(?:init|boot|setup|loader|cook|test)s?\Z", re.IGNORECASE)
C_ABI_HEADER_TRAP_RE = re.compile(
    r"\bstd::|\btemplate\s*<|\bclass\s+|\bnamespace\s+|\bvirtual\s+|\bthrow\b|\bnoexcept\b|\btry\b|\bcatch\b|\boperator\s*[^\w\s]"
    r"|\busing\s+[A-Za-z_][A-Za-z0-9_]*\s*=|\bnullptr\b|\bconstexpr\b|:\s*(?:public|private|protected)\b"
    r"|\bstruct\s+[A-Za-z_][A-Za-z0-9_]*\s*:\s*[A-Za-z_]|\benum\s+(?:class|struct)\b|\benum\s+(?:(?:class|struct)\s+)?(?:[A-Za-z_][A-Za-z0-9_]*\s*)?:"
)
C_ABI_STD_INCLUDE_RE = re.compile(
    r"#\s*include\s*<(?:vector|string|string_view|memory|map|unordered_map|set|unordered_set|deque|list|functional|iostream|algorithm|ranges|thread|chrono|expected|format|filesystem|cstdint|cstdbool|cmath|climits|cfloat|cinttypes|stdexcept|optional|variant|span|array|atomic|mutex|tuple|utility|type_traits|bit|concepts|cstdio|cstdlib|cstddef|cstring|cassert|sstream|fstream|new|exception|typeinfo|future|shared_mutex|numeric|random|iosfwd)>"
)
LEGACY_GL_TRAP_RE = re.compile(r'#\s*include\s*[<"](?:GL/glew\.h|GL/gl\.h|glad/glad\.h|glad/gl\.h)[>"]', re.IGNORECASE)
LEGACY_DX11_TRAP_RE = re.compile(r'#\s*include\s*[<"]d3d11\.h[>"]', re.IGNORECASE)
LEGACY_RENDER_TRAP_RE = re.compile(
    r'#\s*include\s*[<"](?:GL/glew\.h|GL/gl\.h|glad/glad\.h|glad/gl\.h|d3d11\.h)[>"]',
    re.IGNORECASE,
)
LEGACY_SDL2_TRAP_RE = re.compile(r'#\s*include\s*[<"]SDL2/[^">]+[>"]', re.IGNORECASE)
LEGACY_BULLET_TRAP_RE = re.compile(r'#\s*include\s*[<"](?:btBulletDynamicsCommon\.h|(?:bullet|BulletDynamics|BulletCollision|LinearMath)/[^">]+)[>"]')
LEGACY_BOX2D_V2_TRAP_RE = re.compile(r'#\s*include\s*[<"](?:Box2D/Box2D\.h|box2d/b2_[^">]+\.h)[>"]')
LEGACY_BULLET_BOX_RE = re.compile(
    r'#\s*include\s*[<"](?:btBulletDynamicsCommon\.h|(?:bullet|BulletDynamics|BulletCollision|LinearMath)/[^">]+|Box2D/Box2D\.h|box2d/b2_[^">]+\.h)[>"]',
)
PHYSX_HEADER_RE = re.compile(r'#\s*include\s*[<"]PxPhysicsAPI\.h[>"]')
LEGACY_GAPI_FAMILIES: dict[str, re.Pattern[str]] = {
    "opengl": re.compile(r"(?<![a-z0-9])(?:opengl(?:[\s._-]*es)?(?:[\s._-]*\d+(?:[._]\d+)*)?(?:[\s._-]*es)?|gles(?:[\s._-]*[23](?:[._]\d+)?)?)(?![a-z0-9])", re.IGNORECASE),
    "dx11": re.compile(r"(?<![a-z0-9])(?:dx|d3d|directx|direct3d)[\s._-]*11(?:[._]\d+)*(?![a-z0-9])", re.IGNORECASE),
    "webgl": re.compile(r"(?<![a-z0-9])webgl(?:[\s._-]*2)?(?![a-z0-9])", re.IGNORECASE),
}
LEGACY_GAPI_DECL_RE = re.compile(
    r"(?<![a-z0-9])(?:opengl(?:[\s._-]*es)?(?:[\s._-]*\d+(?:[._]\d+)*)?(?:[\s._-]*es)?|gles(?:[\s._-]*[23](?:[._]\d+)?)?|(?:dx|d3d|directx|direct3d)[\s._-]*11(?:[._]\d+)*|webgl(?:[\s._-]*2)?)(?![a-z0-9])",
    re.IGNORECASE,
)
LEGACY_SDL2_DECL_RE = re.compile(r"(?<![a-z0-9])sdl[\s._-]*2(?:[._]\d+)*(?![a-z0-9])", re.IGNORECASE)
LEGACY_PHYS_FAMILIES: dict[str, re.Pattern[str]] = {
    "bullet": re.compile(r"(?<![a-z0-9])bullet(?:[\s._-]*[23](?:[._]\d+)*)?(?![a-z0-9])", re.IGNORECASE),
    "box2d_v2": re.compile(r"(?<![a-z0-9])box2d[\s._-]*v?2(?:[._]\d+)*(?![a-z0-9])", re.IGNORECASE),
    "physx3": re.compile(r"(?<![a-z0-9])physx[\s._-]*3(?:[._]\d+)*(?![a-z0-9])", re.IGNORECASE),
}
LEGACY_PHYS_DECL_RE = re.compile(
    r"(?<![a-z0-9])(?:bullet(?:[\s._-]*[23](?:[._]\d+)*)?|physx[\s._-]*3(?:[._]\d+)*|box2d[\s._-]*v?2(?:[._]\d+)*)(?![a-z0-9])",
    re.IGNORECASE,
)
MODERN_PHYSX_DECL_RE = re.compile(
    r"(?<![a-z0-9])physx(?![\s._-]*[123](?![0-9]))(?:[\s._-]*(?:4|5)(?:[._]\d+)*)?(?![a-z0-9])",
    re.IGNORECASE,
)
LEGACY_SHADER_DECL_RE = re.compile(r"(?<![a-z0-9])glsl(?:[\s._-]*(?:es|\d+))*(?![a-z0-9])", re.IGNORECASE)
MILESTONE_ID_RE = re.compile(r"^M[0-9]+\Z")


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant '{token}' is not allowed")


def _strip_comments_preserve_lines(
    text: str, ext: str = "", *, strip_strings: bool = False
) -> str:
    """State-machine comment stripper safe against Rust lifetimes, C# @ verbatim strings, and C++14 digit separators."""
    return _scan_source(text, ext, strip_strings=strip_strings)[0]


def _scan_source(text: str, ext: str = "", *, strip_strings: bool = False) -> tuple[str, set[int]]:
    """Return (stripped_code, cold_path_lines_1based) keeping exact line numbers and ignoring string literals for markers."""
    out: list[str] = []
    comment_lines: list[list[str]] = [[]]
    lineno = 1
    i = 0
    n = len(text)
    in_block = False
    in_line = False
    in_dq = False
    in_verbatim_cs = False
    raw_end: str | None = None
    in_sq = False

    def _newline() -> None:
        nonlocal lineno
        out.append("\n")
        lineno += 1
        comment_lines.append([])

    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if in_line:
            if ch == "\n":
                in_line = False
                _newline()
            else:
                out.append(" ")
                comment_lines[-1].append(ch)
            i += 1
        elif in_block:
            if ch == "*" and nxt == "/":
                out.extend((" ", " "))
                in_block = False
                i += 2
            elif ch == "\n":
                _newline()
                i += 1
            else:
                out.append(" ")
                comment_lines[-1].append(ch)
                i += 1
        elif raw_end is not None:
            if text.startswith(raw_end, i):
                end_len = len(raw_end)
                out.extend(" " * end_len)
                raw_end = None
                i += end_len
            elif ch == "\n":
                _newline()
                i += 1
            else:
                out.append(" ")
                i += 1
        elif in_verbatim_cs:
            if ch == '"' and nxt == '"':
                out.extend((" ", " ") if strip_strings else ('"', '"'))
                i += 2
            elif ch == '"':
                out.append(ch)
                in_verbatim_cs = False
                i += 1
            elif ch == "\n":
                _newline()
                i += 1
            else:
                out.append(" " if strip_strings else ch)
                i += 1
        elif in_dq:
            if ch == "\\" and i + 1 < n:
                out.extend((" ", " ") if strip_strings else (ch, nxt))
                i += 2
            elif ch == '"':
                out.append(ch)
                in_dq = False
                i += 1
            elif ch == "\n":
                _newline()
                i += 1
            else:
                out.append(" " if strip_strings else ch)
                i += 1
        elif in_sq:
            if ch == "\\" and i + 1 < n:
                out.extend((" ", " ") if strip_strings else (ch, nxt))
                i += 2
            elif ch == "'":
                out.append(ch)
                in_sq = False
                i += 1
            elif ch == "\n":
                in_sq = False
                _newline()
                i += 1
            else:
                out.append(" " if strip_strings else ch)
                i += 1
        else:
            prev_ch = text[i - 1] if i > 0 else ""
            if ch == "/" and nxt == "/":
                out.extend((" ", " "))
                in_line = True
                i += 2
            elif ch == "/" and nxt == "*":
                out.extend((" ", " "))
                in_block = True
                i += 2
            elif ext == ".cs" and ((ch == "@" and text[i : i + 3] == '@$"') or (ch == "$" and text[i : i + 3] == '$@"')):
                in_verbatim_cs = True
                out.extend(list(text[i : i + 3]))
                i += 3
            elif ext == ".cs" and ch == "@" and nxt == '"':
                in_verbatim_cs = True
                out.extend(("@", '"'))
                i += 2
            elif ext == ".cs" and text.startswith('"""', i):
                q_len = 3
                while i + q_len < n and text[i + q_len] == '"':
                    q_len += 1
                raw_end = '"' * q_len
                out.extend(" " * q_len)
                i += q_len
            elif ext in CPP_EXTS and (
                (ch == "R" and nxt == '"' and not (prev_ch.isalnum() or prev_ch == "_"))
                or (
                    text[i : i + 2] in {"LR", "uR", "UR"}
                    and i + 2 < n
                    and text[i + 2] == '"'
                    and not (prev_ch.isalnum() or prev_ch == "_")
                )
                or (
                    text[i : i + 3] == "u8R"
                    and i + 3 < n
                    and text[i + 3] == '"'
                    and not (prev_ch.isalnum() or prev_ch == "_")
                )
            ):
                q_pos = text.find('"', i)
                paren_i = text.find("(", q_pos + 1, min(n, q_pos + 19))
                delim = text[q_pos + 1 : paren_i] if paren_i != -1 else None
                if delim is not None and not any(c in delim for c in " \t\v\f\r\n()\\"):
                    raw_end = f"){delim}\""
                    prefix_s = text[i : paren_i + 1]
                    out.extend((" " * len(prefix_s)) if strip_strings else prefix_s)
                    i = paren_i + 1
                else:
                    out.append(ch)
                    i += 1
            elif ext == ".rs" and (ch == "r" or (ch == "b" and nxt == "r")) and not (prev_ch.isalnum() or prev_ch == "_"):
                k = i + (2 if ch == "b" else 1)
                hashes = 0
                while k + hashes < n and text[k + hashes] == "#":
                    hashes += 1
                if k + hashes < n and text[k + hashes] == '"':
                    raw_end = '"' + ("#" * hashes)
                    prefix_s = text[i : k + hashes + 1]
                    out.extend((" " * len(prefix_s)) if strip_strings else prefix_s)
                    i = k + hashes + 1
                else:
                    out.append(ch)
                    i += 1
            elif ch == '"':
                in_dq = True
                out.append(ch)
                i += 1
            elif ch == "'":
                if ext == ".rs":
                    is_char = (
                        (i + 2 < n and text[i + 2] == "'" and text[i + 1] not in {"\\", "\n"})
                        or (i + 3 < n and text[i + 1] == "\\" and text[i + 3] == "'")
                    )
                    if is_char:
                        in_sq = True
                elif ext in CPP_EXTS:
                    if not (prev_ch.isalnum() and nxt.isalnum()):
                        in_sq = True
                else:
                    in_sq = True
                out.append(ch)
                i += 1
            elif ch == "\n":
                _newline()
                i += 1
            else:
                out.append(ch)
                i += 1

    cold_lines: set[int] = set()
    in_cold = False
    for idx, chars in enumerate(comment_lines, start=1):
        ctext = "".join(chars).lower()
        if "cold-path-begin" in ctext:
            in_cold = True
            cold_lines.add(idx)
        elif "cold-path-end" in ctext:
            in_cold = False
        elif in_cold or re.search(r"\bcold-path\b", ctext):
            cold_lines.add(idx)
    return "".join(out), cold_lines


def _resolve_path(root: Path, raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (root / p)


def _load_profile(engine_dir: Path) -> tuple[dict[str, Any] | None, list[str]]:
    profile_path = engine_dir / "profile.json"
    if not profile_path.is_file():
        return None, [f"missing profile.json at {profile_path}"]
    try:
        profile = json.loads(profile_path.read_text(encoding="utf-8"), parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        return None, [f"invalid profile.json: {exc}"]

    if not isinstance(profile, dict):
        return None, ["profile.json root must be an object"]
    expected_types = {
        "project_name": str,
        "capabilities": dict,
        "stack": dict,
        "modules": list,
        "milestones": list,
        "adrs": list,
    }
    for key, typ in expected_types.items():
        if key not in profile or not isinstance(profile[key], typ):
            return None, [f"profile.json missing or invalid '{key}' ({typ.__name__})"]
    for skey in ("graphics_api", "shader_language", "physics"):
        if not isinstance(profile["stack"].get(skey), str):
            return None, [f"profile.json stack.{skey} must be a string"]

    seen_mods: set[str] = set()
    for mod in profile["modules"]:
        if not isinstance(mod, dict):
            return None, ["profile.json modules items must be objects"]
        name = mod.get("name", "")
        layer = mod.get("layer")
        if not isinstance(name, str) or not name or not isinstance(layer, int) or isinstance(layer, bool) or not (0 <= layer <= 6):
            return None, [f"invalid module entry '{name}' layer '{layer}'"]
        if not isinstance(mod.get("depends_on", []), list):
            return None, [f"module '{name}' depends_on must be a list"]
        if name in seen_mods:
            return None, [f"duplicate module '{name}'"]
        seen_mods.add(name)

    for ms in profile["milestones"]:
        if not isinstance(ms, dict) or not isinstance(ms.get("id"), str):
            return None, ["profile.json milestones items must be objects with string 'id'"]
        gates = ms.get("headless_gates", [])
        if not isinstance(gates, list) or not all(isinstance(g, str) for g in gates):
            return None, [f"milestone '{ms.get('id')}' headless_gates must be a list of strings"]
    for adr in profile["adrs"]:
        if not isinstance(adr, dict) or not isinstance(adr.get("topic"), str) or not isinstance(adr.get("status"), str):
            return None, ["profile.json adrs items must be objects with string 'topic' and 'status'"]
    return profile, []


def _normalize_key(name: str) -> str:
    """Normalize snake_case, kebab-case, spaces, and PascalCase/CamelCase identifiers (keeping Render2D -> render2d)."""
    s = re.sub(r"([a-z])([A-Z])", r"\1_\2", name.strip())
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    return re.sub(r"[-\s_.]+", "_", s).lower()


def _build_module_lookup(
    profile: dict[str, Any], custom_map: dict[str, str] | None
) -> tuple[dict[str, dict[str, Any]], dict[str, str], list[tuple[tuple[str, ...], str]], dict[str, str], list[str]]:
    mods_by_name = {m["name"]: m for m in profile["modules"]}
    seg_to_mod: dict[str, str] = {_normalize_key(m["name"]): m["name"] for m in profile["modules"]}
    prefix_to_mod: list[tuple[tuple[str, ...], str]] = []
    file_to_mod: dict[str, str] = {}
    unknown_mapped: list[str] = []
    for folder, mod_name in (custom_map or {}).items():
        if mod_name not in mods_by_name:
            unknown_mapped.append(f"invalid --module-map target module '{mod_name}' for '{folder}' (not in profile.json modules)")
            continue
        p = Path(folder)
        if p.suffix.lower() in SOURCE_EXTS:
            file_to_mod[p.as_posix().lower()] = mod_name
            if len(p.parts) == 1:
                file_to_mod[p.name.lower()] = mod_name
            continue
        parts = tuple(_normalize_key(part) for part in p.parts if part not in {"", "."})
        if len(parts) > 1:
            prefix_to_mod.append((parts, mod_name))
        elif len(parts) == 1:
            seg_to_mod[parts[0]] = mod_name
    prefix_to_mod.sort(key=lambda item: len(item[0]), reverse=True)
    return mods_by_name, seg_to_mod, prefix_to_mod, file_to_mod, unknown_mapped


def _infer_file_module(
    rel_path: Path,
    project_rel_path: Path,
    seg_to_mod: dict[str, str],
    prefix_to_mod: list[tuple[tuple[str, ...], str]],
    file_to_mod: dict[str, str] | None = None,
) -> str | None:
    if file_to_mod:
        for key in (project_rel_path.as_posix().lower(), rel_path.as_posix().lower()):
            if key in file_to_mod:
                return file_to_mod[key]
    for candidate in (project_rel_path, rel_path):
        dir_parts = tuple(_normalize_key(p) for p in candidate.parts[:-1])
        for prefix, mod_name in prefix_to_mod:
            if len(dir_parts) >= len(prefix) and dir_parts[: len(prefix)] == prefix:
                return mod_name
    for candidate in (project_rel_path, rel_path):
        for part in (_normalize_key(p) for p in candidate.parts[:-1]):
            if part in seg_to_mod:
                return seg_to_mod[part]
    if file_to_mod and rel_path.name.lower() in file_to_mod:
        return file_to_mod[rel_path.name.lower()]
    if not rel_path.parts[:-1]:
        stem_norm = _normalize_key(rel_path.stem)
        if stem_norm in seg_to_mod:
            return seg_to_mod[stem_norm]
    return None


def _normalize_gapi(raw: str) -> str:
    s = raw.strip().lower()
    s = re.sub(r"\bsdl[\s-]+gpu\b", "sdl_gpu", s)
    s = re.sub(r"\bsdl[\s-]+renderer\b", "sdl_renderer", s)
    s = re.sub(r"(?<![a-z0-9])(?:directx|direct3d|d3d|dx)[\s._-]*12(?:[._]\d+)*(?![a-z0-9])", "dx12", s)
    s = re.sub(r"(?<![a-z0-9])(?:directx|direct3d|d3d|dx)[\s._-]*11(?:[._]\d+)*(?![a-z0-9])", "dx11", s)
    s = re.sub(r"(?<![a-z0-9])vulkan(?:[\s._-]*\d+(?:[._]\d+)*)?(?![a-z0-9])", "vulkan", s)
    s = re.sub(r"(?<![a-z0-9])metal(?:[\s._-]*\d+(?:[._]\d+)*)?(?![a-z0-9])", "metal", s)
    s = re.sub(r"(?<![a-z0-9])webgl(?:[\s._-]*2)?(?![a-z0-9])", "webgl", s)
    s = re.sub(
        r"(?<![a-z0-9])(?:opengl(?:[\s._-]*es)?(?:[\s._-]*\d+(?:[._]\d+)*)?(?:[\s._-]*es)?|gles(?:[\s._-]*[23](?:[._]\d+)?)?)(?![a-z0-9])",
        "opengl",
        s,
    )
    return s


def _gapi_tokens(raw: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9_]+", _normalize_gapi(raw)) if t}


def _match_import_path(
    raw_path: str,
    seg_to_mod: dict[str, str],
    prefix_to_mod: list[tuple[tuple[str, ...], str]],
    file_to_mod: dict[str, str] | None = None,
    *,
    allow_stem: bool = False,
    first_dir_only: bool = False,
    project_root_ns: set[str] | None = None,
) -> list[str]:
    p = Path(raw_path)
    raw_norm = p.as_posix().lower().lstrip("./")
    if file_to_mod:
        if raw_norm in file_to_mod:
            return [file_to_mod[raw_norm]]
        if not p.parts[:-1] and p.name.lower() in file_to_mod:
            return [file_to_mod[p.name.lower()]]
    norm_dirs = tuple(_normalize_key(part) for part in p.parts[:-1] if part not in {".", ".."})
    for prefix, mod_name in prefix_to_mod:
        cand_prefixes = [prefix]
        if len(prefix) > 1 and prefix[0] in {"src", "source", "include", "crates", "engine"}:
            cand_prefixes.append(prefix[1:])
        for pref in cand_prefixes:
            for start in range(len(norm_dirs) - len(pref) + 1):
                if norm_dirs[start : start + len(pref)] == pref:
                    return [mod_name]
    hits: list[str] = []
    if first_dir_only and norm_dirs:
        if project_root_ns and norm_dirs[0] in project_root_ns and len(norm_dirs) > 1:
            scan_dirs = norm_dirs[1:]
        else:
            scan_dirs = norm_dirs[:1]
    else:
        scan_dirs = norm_dirs
    for seg in scan_dirs:
        if seg in seg_to_mod:
            hits.append(seg_to_mod[seg])
            break
    if allow_stem and not norm_dirs and not hits and p.stem:
        stem_norm = _normalize_key(p.stem)
        if stem_norm not in {"std", "builtin", "root"} and stem_norm in seg_to_mod:
            hits.append(seg_to_mod[stem_norm])
    return hits


def _split_top_level_commas(expr: str) -> list[str]:
    items: list[str] = []
    cur: list[str] = []
    depth = 0
    for ch in expr:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            item = "".join(cur).strip()
            if item:
                items.append(item)
            cur.clear()
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        items.append(tail)
    return items


def _parse_rust_use_body(body: str, seg_to_mod: dict[str, str], project_root_ns: set[str] | None = None) -> list[str]:
    targets: list[str] = []
    root_ns = project_root_ns or {"engine"}

    def _strip_rel(s: str) -> tuple[str, bool]:
        s = s.strip().rstrip(";").strip()
        if s.startswith("::"):
            s = s[2:].strip()
        rel = False
        for prefix in ("crate::", "super::", "self::"):
            while s.startswith(prefix):
                rel = True
                s = s[len(prefix):]
        return s, rel

    def _is_std_path(parts: list[str], rel_flag: bool) -> bool:
        if rel_flag or not parts:
            return False
        root = _normalize_key(parts[0])
        if root in RUST_STD_ROOTS:
            return True
        return root == "core" and len(parts) > 1 and parts[1] in RUST_STD_CORE_SUBMODS

    def _collect(expr: str, rel_flag: bool) -> None:
        expr, local_rel = _strip_rel(expr)
        eff_rel = rel_flag or local_rel
        if not expr:
            return
        if "{" in expr and "}" in expr:
            b_idx = expr.find("{")
            r_idx = expr.rfind("}")
            head = expr[:b_idx]
            inner = expr[b_idx + 1 : r_idx]
            head_parts = [hp.strip() for hp in head.strip(":").split("::") if hp.strip()]
            if not eff_rel and head_parts:
                h0 = _normalize_key(head_parts[0])
                if h0 in RUST_STD_ROOTS:
                    return
                if h0 == "core":
                    first_sub = [head_parts[1]] if len(head_parts) > 1 else [it.split("::")[0].split("{")[0].strip() for it in _split_top_level_commas(inner)]
                    if first_sub and all(s in RUST_STD_CORE_SUBMODS for s in first_sub if s):
                        return
            matched_head = False
            for hp in head_parts:
                hp_norm = _normalize_key(hp)
                if hp_norm in seg_to_mod:
                    targets.append(seg_to_mod[hp_norm])
                    matched_head = True
                    break
            if matched_head:
                for sub_item in _split_top_level_commas(inner):
                    if re.match(r"^(?:super|crate)::", sub_item.strip()):
                        _collect(sub_item, True)
            else:
                if head_parts and not eff_rel and _normalize_key(head_parts[0]) not in root_ns:
                    return
                child_rel = eff_rel or (bool(head_parts) and _normalize_key(head_parts[0]) in root_ns)
                for sub_item in _split_top_level_commas(inner):
                    _collect(sub_item, child_rel)
        else:
            expr_head = re.split(r"\s+as\s+", expr, maxsplit=1)[0].strip()
            parts = [p.strip() for p in expr_head.split("::") if p.strip()]
            if _is_std_path(parts, eff_rel) or not parts:
                return
            p0 = _normalize_key(parts[0])
            if p0 in seg_to_mod:
                targets.append(seg_to_mod[p0])
            elif p0 in root_ns:
                for p in parts[1:]:
                    pn = _normalize_key(p)
                    if pn in seg_to_mod:
                        targets.append(seg_to_mod[pn])
                        break

    _collect(body, False)
    return targets


def _iter_source_imports(
    comment_stripped: str,
    code_only: str,
    ext: str,
    seg_to_mod: dict[str, str],
    prefix_to_mod: list[tuple[tuple[str, ...], str]],
    file_to_mod: dict[str, str],
    project_root_ns: set[str],
) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    if ext == ".rs":
        lines = code_only.splitlines()
        use_buf: list[str] = []
        use_start = 0
        for lineno, line in enumerate(lines, start=1):
            if use_buf:
                if ";" in line:
                    head_part, remainder = line.split(";", 1)
                    use_buf.append(head_part.strip())
                    for tgt in _parse_rust_use_body(" ".join(use_buf), seg_to_mod, project_root_ns):
                        found.append((use_start, tgt))
                    use_buf.clear()
                    tail_line = remainder
                else:
                    use_buf.append(line.strip())
                    continue
            else:
                tail_line = line

            parts = [p.strip() for p in tail_line.split(";")]
            trailing_unclosed = tail_line and not tail_line.rstrip().endswith(";")
            for idx, part in enumerate(parts):
                if not part:
                    continue
                is_last_unclosed = trailing_unclosed and idx == len(parts) - 1
                m = RUST_USE_START_RE.match(part)
                if m:
                    rest = m.group(1)
                    if is_last_unclosed:
                        use_buf = [rest.strip()]
                        use_start = lineno
                    else:
                        for tgt in _parse_rust_use_body(rest, seg_to_mod, project_root_ns):
                            found.append((lineno, tgt))
                    continue
                if not is_last_unclosed:
                    m2 = RUST_MOD_RE.match(part + ";")
                    if m2:
                        norm = _normalize_key(m2.group(1))
                        if norm in seg_to_mod:
                            found.append((lineno, seg_to_mod[norm]))
                for prefix_kw, fqn_chain in RUST_INLINE_FQN_RE.findall(part):
                    segs = [s for s in fqn_chain.split("::") if s]
                    if not segs:
                        continue
                    n0 = _normalize_key(segs[0])
                    if not prefix_kw:
                        if n0 in RUST_STD_ROOTS:
                            continue
                        if n0 == "core" and len(segs) > 1 and segs[1] in RUST_STD_CORE_SUBMODS:
                            continue
                    if n0 in seg_to_mod:
                        found.append((lineno, seg_to_mod[n0]))
                    elif n0 in project_root_ns:
                        for seg in segs[1:]:
                            sn = _normalize_key(seg)
                            if sn in seg_to_mod:
                                found.append((lineno, seg_to_mod[sn]))
                                break
        return found

    if ext == ".cs":
        for lineno, line in enumerate(code_only.splitlines(), start=1):
            parts = [p.strip() for p in line.split(";") if p.strip()]
            for part in parts:
                m = CSHARP_USING_RE.match(part + ";")
                if m:
                    raw_segs = m.group(1).split(".")
                    first_norm = _normalize_key(raw_segs[0])
                    if raw_segs[0].lower() in STD_CSHARP_ROOTS:
                        continue
                    if first_norm in seg_to_mod:
                        found.append((lineno, seg_to_mod[first_norm]))
                    else:
                        for idx, seg in enumerate(raw_segs):
                            if _normalize_key(seg) in project_root_ns:
                                for tail_seg in raw_segs[idx + 1:]:
                                    norm = _normalize_key(tail_seg)
                                    if norm in seg_to_mod:
                                        found.append((lineno, seg_to_mod[norm]))
                                break
                else:
                    for fqn in CSHARP_INLINE_FQN_RE.findall(part):
                        clean_fqn = fqn.removeprefix("global::")
                        segs = clean_fqn.split(".")
                        if segs[0].lower() in STD_CSHARP_ROOTS:
                            continue
                        first_norm = _normalize_key(segs[0])
                        if first_norm in seg_to_mod:
                            found.append((lineno, seg_to_mod[first_norm]))
                            continue
                        for idx, seg in enumerate(segs):
                            if _normalize_key(seg) in project_root_ns:
                                for tail_seg in segs[idx + 1:]:
                                    norm = _normalize_key(tail_seg)
                                    if norm in seg_to_mod:
                                        found.append((lineno, seg_to_mod[norm]))
                                break
        return found

    for lineno, line in enumerate(comment_stripped.splitlines(), start=1):
        if ext in CPP_EXTS:
            m = CPP_INCLUDE_RE.match(line)
            if m:
                is_quote = m.group(1) == '"'
                for tgt in _match_import_path(
                    m.group(2), seg_to_mod, prefix_to_mod, file_to_mod,
                    allow_stem=is_quote, first_dir_only=not is_quote, project_root_ns=project_root_ns,
                ):
                    found.append((lineno, tgt))
            else:
                m_imp = CPP_MODULE_IMPORT_RE.match(line)
                if m_imp:
                    imp_segs = [s for s in re.split(r"[.:]+", m_imp.group(1)) if s]
                    if imp_segs:
                        root_seg = _normalize_key(imp_segs[0])
                        if root_seg in seg_to_mod:
                            found.append((lineno, seg_to_mod[root_seg]))
                        elif root_seg in project_root_ns:
                            for seg in imp_segs[1:]:
                                sn = _normalize_key(seg)
                                if sn in seg_to_mod:
                                    found.append((lineno, seg_to_mod[sn]))
                                    break
        elif ext == ".zig":
            for raw_imp in ZIG_IMPORT_RE.findall(line):
                for tgt in _match_import_path(raw_imp, seg_to_mod, prefix_to_mod, file_to_mod, allow_stem=True):
                    found.append((lineno, tgt))
    return found


def run_layer_check(
    src_roots: list[Path],
    project_root: Path,
    profile: dict[str, Any],
    custom_map: dict[str, str] | None,
) -> tuple[dict[str, Any], list[str]]:
    mods_by_name, seg_to_mod, prefix_to_mod, file_to_mod, unknown_mapped = _build_module_lookup(profile, custom_map)
    editor_mode = profile["capabilities"].get("editor")
    has_editor_app = any(_normalize_key(m["name"]) == "editor_app" and m["layer"] == 4 for m in profile["modules"])
    project_root_ns = {"engine", _normalize_key(profile["project_name"])}
    violations: list[dict[str, Any]] = []
    observed_edges: dict[str, dict[str, tuple[str, int]]] = {m: {} for m in mods_by_name}
    files_scanned = 0

    for src_root in src_roots:
        if not src_root.is_dir():
            violations.append({
                "file": str(src_root), "line": 1, "from_module": "unknown", "from_layer": 0,
                "to_module": "unknown", "to_layer": 0, "reason": f"source directory not found: {src_root}",
            })
            continue

        root_files = 0
        for path in sorted(src_root.rglob("*")):
            ext = path.suffix.lower()
            if not path.is_file() or ext not in SOURCE_EXTS:
                continue
            rel = path.relative_to(src_root)
            if any(part.lower() in SKIP_SUBDIRS for part in rel.parts[:-1]):
                continue
            files_scanned += 1
            root_files += 1
            try:
                proj_rel = path.relative_to(project_root)
            except ValueError:
                proj_rel = rel
            from_mod = _infer_file_module(rel, proj_rel, seg_to_mod, prefix_to_mod, file_to_mod)
            if not from_mod:
                violations.append({
                    "file": str(rel.as_posix()), "line": 1,
                    "from_module": "unknown", "from_layer": 0,
                    "to_module": "unknown", "to_layer": 0,
                    "reason": "unmapped module path: directory matches no declared profile.json module (pass --module-map)",
                })
                continue
            from_info = mods_by_name[from_mod]
            from_layer = from_info["layer"]
            declared_deps = set(from_info.get("depends_on", []))
            raw_text = path.read_text(encoding="utf-8", errors="replace")
            cleaned = _strip_comments_preserve_lines(raw_text, ext, strip_strings=False)
            code_only = _strip_comments_preserve_lines(raw_text, ext, strip_strings=True)

            is_forbidden_l4_imgui = from_layer == 4 and (
                editor_mode in {"none", "hot_reload_data", "c_abi_external"}
                or _normalize_key(from_mod) in {"runtime_server", "dedicated_server", "server_app"}
                or (profile.get("tier_anchor") in {"T2_modern_3d_aa", "T3_2027_3d_aaa"} and _normalize_key(from_mod) != "editor_app")
                or (has_editor_app and _normalize_key(from_mod) != "editor_app")
            )
            is_forbidden_l5_imgui = (from_layer == 5 and editor_mode == "c_abi_external")
            if ext in CPP_EXTS and (from_layer <= 3 or is_forbidden_l4_imgui or is_forbidden_l5_imgui):
                for lineno, line in enumerate(cleaned.splitlines(), start=1):
                    if IMGUI_INCLUDE_RE.match(line):
                        violations.append({
                            "file": str(rel.as_posix()), "line": lineno,
                            "from_module": from_mod, "from_layer": from_layer,
                            "to_module": "editor", "to_layer": 4,
                            "reason": f"ImGui headers restricted to Layer >= 4 editor targets, prohibited in L{from_layer} '{from_mod}'",
                        })

            for lineno, to_mod in _iter_source_imports(
                cleaned, code_only, ext, seg_to_mod, prefix_to_mod, file_to_mod, project_root_ns,
            ):
                if to_mod == from_mod:
                    continue
                to_layer = mods_by_name[to_mod]["layer"]
                observed_edges[from_mod].setdefault(to_mod, (str(rel.as_posix()), lineno))
                if to_layer > from_layer:
                    violations.append({
                        "file": str(rel.as_posix()), "line": lineno,
                        "from_module": from_mod, "from_layer": from_layer,
                        "to_module": to_mod, "to_layer": to_layer,
                        "reason": f"upward layer dependency: '{from_mod}' (L{from_layer}) imports '{to_mod}' (L{to_layer})",
                    })
                elif from_layer == 6 and editor_mode == "c_abi_external" and to_layer not in {5, 6}:
                    violations.append({
                        "file": str(rel.as_posix()), "line": lineno,
                        "from_module": from_mod, "from_layer": from_layer,
                        "to_module": to_mod, "to_layer": to_layer,
                        "reason": f"C-ABI editor bypass: L6 '{from_mod}' may import only L5 ABI (or sibling L6) modules, not '{to_mod}' (L{to_layer})",
                    })
                elif to_mod not in declared_deps:
                    violations.append({
                        "file": str(rel.as_posix()), "line": lineno,
                        "from_module": from_mod, "from_layer": from_layer,
                        "to_module": to_mod, "to_layer": to_layer,
                        "reason": f"undeclared module import: '{from_mod}' imports '{to_mod}' outside profile.json depends_on",
                    })

        if root_files == 0:
            violations.append({
                "file": str(src_root), "line": 1, "from_module": "unknown", "from_layer": 0,
                "to_module": "unknown", "to_layer": 0, "reason": f"no source files found under {src_root}",
            })

    state: dict[str, int] = {}

    def dfs(node: str, trail: list[str]) -> None:
        state[node] = 1
        for nxt, (fpath, lno) in observed_edges.get(node, {}).items():
            if state.get(nxt) == 1:
                cycle = " -> ".join(trail[trail.index(nxt):] + [nxt]) if nxt in trail else f"{node} -> {nxt}"
                violations.append({
                    "file": fpath, "line": lno, "from_module": node, "from_layer": mods_by_name[node]["layer"],
                    "to_module": nxt, "to_layer": mods_by_name[nxt]["layer"],
                    "reason": f"source import cycle detected ({cycle})",
                })
            elif state.get(nxt, 0) == 0:
                dfs(nxt, trail + [nxt])
        state[node] = 2

    for mod_name in mods_by_name:
        if state.get(mod_name, 0) == 0:
            dfs(mod_name, [mod_name])

    return {"status": "fail" if (violations or unknown_mapped) else "pass", "files_scanned": files_scanned, "violations": violations}, unknown_mapped


def _classify_if_expr(expr: str) -> str:
    """Return 'spirv_only', 'not_spirv' (pure negation only), or 'other' for HLSL preprocessor expressions."""
    s = expr.strip()
    if not SPIRV_IDENT_RE.search(s) or any(op in s for op in ("||", "==", "!=", "^", "<", ">")):
        return "other"
    if re.fullmatch(r"!\s*(?:defined\s*(?:\(\s*__spirv__\s*\)|\s+__spirv__)|\(\s*__spirv__\s*\)|__spirv__)", s):
        return "not_spirv"
    conjuncts = [c.strip() for c in s.split("&&")]
    has_pos_spirv = any(
        re.fullmatch(r"(?:\(\s*)?(?:defined\s*(?:\(\s*__spirv__\s*\)|\s+__spirv__)|__spirv__)(?:\s*\))?", c)
        for c in conjuncts
    )
    if has_pos_spirv and all(
        (not SPIRV_IDENT_RE.search(c))
        or re.fullmatch(r"(?:\(\s*)?(?:defined\s*(?:\(\s*__spirv__\s*\)|\s+__spirv__)|__spirv__)(?:\s*\))?", c)
        for c in conjuncts
    ):
        return "spirv_only"
    return "other"


def _check_hlsl_spirv_guards(shader_path: Path, rel_str: str, is_sdl_gpu: bool = False) -> list[dict[str, Any]]:
    cleaned = _strip_comments_preserve_lines(shader_path.read_text(encoding="utf-8", errors="replace"), ".hlsl")
    violations: list[dict[str, Any]] = []
    guard_stack: list[str] = []

    for lineno, line in enumerate(cleaned.splitlines(), start=1):
        pp = PP_DIRECTIVE_RE.match(line)
        if pp:
            kind, expr = pp.group(1).lower(), pp.group(2)
            if kind == "if":
                guard_stack.append(_classify_if_expr(expr))
            elif kind == "ifdef":
                guard_stack.append("spirv_only" if re.fullmatch(r"\s*__spirv__\s*", expr) else "other")
            elif kind == "ifndef":
                guard_stack.append("not_spirv" if re.fullmatch(r"\s*__spirv__\s*", expr) else "other")
            elif kind == "elif" and guard_stack:
                guard_stack[-1] = _classify_if_expr(expr)
            elif kind == "else" and guard_stack:
                guard_stack[-1] = "spirv_only" if guard_stack[-1] == "not_spirv" else "other"
            elif kind == "endif" and guard_stack:
                guard_stack.pop()
            continue

        if is_sdl_gpu and re.search(r"\[?\[\s*vk::push_constant\b", line):
            violations.append({
                "file": rel_str,
                "line": lineno,
                "reason": "[[vk::push_constant]] unsupported under sdl_gpu (use space0..3 uniform/storage buffers)",
            })
        elif VK_ATTR_RE.search(line) and "spirv_only" not in guard_stack:
            violations.append({
                "file": rel_str,
                "line": lineno,
                "reason": "[[vk::...]] attribute outside positive __spirv__ guard fails DXIL dxc -WX builds",
            })
    return violations


def _check_sdl_gpu_stage_bindings(
    cleaned: str,
    ext: str,
    rel_str: str,
    is_hlsl: bool,
    targets_dxil: bool,
    targets_spirv: bool = True,
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    if is_hlsl:
        entries = _detect_hlsl_entries(cleaned, rel_str)
        has_vs = any(m.startswith("vs_") for m, _ in entries)
        has_fs = any(m.startswith("ps_") for m, _ in entries)
        has_cs = any(m.startswith("cs_") for m, _ in entries)
    else:
        has_vs = bool(re.search(r'\[shader\(\s*"vertex"\s*\)\]', cleaned, re.IGNORECASE))
        has_fs = bool(re.search(r'\[shader\(\s*"(?:pixel|fragment)"\s*\)\]', cleaned, re.IGNORECASE))
        has_cs = bool(re.search(r'\[shader\(\s*"compute"\s*\)\]', cleaned, re.IGNORECASE))

    if (has_vs or has_fs) and has_cs:
        violations.append({
            "file": rel_str,
            "line": 1,
            "reason": "SDL_GPU shaders cannot mix graphics (VS/FS) and compute stages in the same file",
        })

    if (has_vs or has_fs) and not has_cs:
        uav_re = re.compile(
            r"\b(?:RWTexture(?:1D|2D|3D|1DArray|2DArray|2DMS|2DMSArray)?|RW(?:Buffer|StructuredBuffer|ByteAddressBuffer)"
            r"|AppendStructuredBuffer|ConsumeStructuredBuffer|RasterizerOrdered\w+)\b|:\s*register\s*\(\s*u[0-9]+"
        )
        for lineno, line in enumerate(cleaned.splitlines(), start=1):
            if uav_re.search(line):
                violations.append({
                    "file": rel_str,
                    "line": lineno,
                    "reason": "SDL_GPU graphics shaders (VS/FS) do not support RW/u UAV bindings (compute only)",
                })

    lines = cleaned.splitlines()
    stmt_buf: list[str] = []
    stmt_start = 1
    space_t_slots: dict[int, list[tuple[int, int, int]]] = {}
    space_vk_slots: dict[int, list[tuple[int, int, int]]] = {}
    space_u_slots: dict[int, list[tuple[int, int, int]]] = {}
    space_vk_u_slots: dict[int, list[tuple[int, int, int]]] = {}
    sampler_re = re.compile(r"\bSampler(?:1D|2D|3D|Cube|2DMS)(?:Array)?(?:Shadow)?\b")
    sampler_cat_re = re.compile(r"\bSampler(?:1D|2D|3D|Cube|2DMS)(?:Array)?(?:Shadow)?\b|\bSampler(?:State|ComparisonState)\b")
    tex_cat_re = re.compile(r"\bTexture(?:1D|2D|3D|Cube|2DMS)(?:Array)?(?:Shadow)?\b")
    buf_cat_re = re.compile(r"\b(?:StructuredBuffer|ByteAddressBuffer|Buffer)\b")
    rw_tex_re = re.compile(r"\bRWTexture(?:1D|2D|3D|1DArray|2DArray|2DMS|2DMSArray)?\b")
    rw_buf_re = re.compile(r"\b(?:RW(?:Buffer|StructuredBuffer|ByteAddressBuffer)|AppendStructuredBuffer|ConsumeStructuredBuffer)\b")
    stage_count = int(has_vs) + int(has_fs) + int(has_cs)
    brace_depth = 0
    stmt_in_block = False

    def _inspect_part(part: str, line_no: int, *, in_block: bool = False) -> None:
        vk_matches = list(re.finditer(r"\[?\[\s*vk::binding\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)\s*\]?\]", part))
        reg_matches = list(re.finditer(r":\s*register\s*\(\s*([tsbu])(\d+)\s*(?:,\s*space(\d+)\s*)?\)", part))
        if not is_hlsl and ext == ".slang":
            if targets_dxil:
                for m_vk in vk_matches:
                    vk_space = int(m_vk.group(2))
                    if vk_space > 0 and not re.search(rf":\s*register\s*\([^;{{\}}]*\bspace{vk_space}\b", part):
                        violations.append({
                            "file": rel_str,
                            "line": line_no,
                            "reason": f"Slang sdl_gpu DXIL drops [[vk::binding(..., {vk_space})]] to space0 without ': register(..., space{vk_space})'",
                        })
                part_no_attr = re.sub(r":\s*register\s*\([^)]*\)|\[?\[\s*vk::binding\s*\([^)]*\)\s*\]?\]", "", part)
                if not in_block and sampler_re.search(part) and "{" not in part and "(" not in part_no_attr:
                    has_t_reg = any(m.group(1).lower() == "t" for m in reg_matches)
                    has_s_reg = any(m.group(1).lower() == "s" for m in reg_matches)
                    if not (has_t_reg and has_s_reg):
                        violations.append({
                            "file": rel_str,
                            "line": line_no,
                            "reason": "Slang sdl_gpu DXIL requires both ': register(tN, spaceX)' and ': register(sN, spaceX)' on combined Sampler*",
                        })
            if targets_spirv:
                for m_reg in reg_matches:
                    rspace = int(m_reg.group(3)) if m_reg.group(3) is not None else 0
                    if not any(int(mv.group(2)) == rspace for mv in vk_matches):
                        violations.append({
                            "file": rel_str,
                            "line": line_no,
                            "reason": f"Slang sdl_gpu SPIR-V requires [[vk::binding(slot, {rspace})]] alongside ': register(..., space{rspace})'",
                        })
            for m_vk in vk_matches:
                vk_slot, vk_space = int(m_vk.group(1)), int(m_vk.group(2))
                for m_reg in reg_matches:
                    rkind = m_reg.group(1).lower()
                    rslot = int(m_reg.group(2))
                    rspace = int(m_reg.group(3)) if m_reg.group(3) is not None else 0
                    if vk_space == rspace and vk_slot != rslot:
                        violations.append({
                            "file": rel_str,
                            "line": line_no,
                            "reason": f"Slang sdl_gpu [[vk::binding({vk_slot}, {vk_space})]] slot mismatch with ': register({rkind}{rslot}, space{rspace})'",
                        })

        is_combined_vk = bool(re.search(r"\[?\[\s*vk::combinedImageSampler\b", part, re.IGNORECASE))
        cat: int | None = None
        if sampler_cat_re.search(part) or (is_combined_vk and tex_cat_re.search(part)):
            cat = 0
        elif tex_cat_re.search(part):
            cat = 1
        elif buf_cat_re.search(part):
            cat = 2

        ucat: int | None = None
        if rw_tex_re.search(part):
            ucat = 0
        elif rw_buf_re.search(part):
            ucat = 1

        for m_reg in reg_matches:
            rkind = m_reg.group(1).lower()
            rslot = int(m_reg.group(2))
            rspace = int(m_reg.group(3)) if m_reg.group(3) is not None else 0
            if stage_count == 1:
                bad_stage = (
                    (has_vs and ((rkind in {"t", "s"} and rspace != 0) or (rkind == "b" and rspace != 1) or rkind == "u"))
                    or (has_fs and ((rkind in {"t", "s"} and rspace != 2) or (rkind == "b" and rspace != 3) or rkind == "u"))
                    or (has_cs and ((rkind in {"t", "s"} and rspace != 0) or (rkind == "u" and rspace != 1) or (rkind == "b" and rspace != 2)))
                )
                if bad_stage:
                    violations.append({
                        "file": rel_str,
                        "line": line_no,
                        "reason": f"SDL_GPU register ({rkind} space{rspace}) violates VS(t/s:0,b:1)/FS(t/s:2,b:3)/CS(t/s:0,u:1,b:2)",
                    })
            else:
                gfx_only = (has_vs or has_fs) and not has_cs
                bad_multi = (
                    rspace >= 4
                    or (gfx_only and ((rkind in {"t", "s"} and rspace not in {0, 2}) or (rkind == "b" and rspace not in {1, 3}) or rkind == "u"))
                    or (not gfx_only and ((rkind in {"t", "s"} and rspace not in {0, 2}) or (rkind == "b" and rspace not in {1, 2, 3}) or (rkind == "u" and rspace != 1)))
                )
                if bad_multi:
                    violations.append({
                        "file": rel_str,
                        "line": line_no,
                        "reason": f"SDL_GPU register ({rkind} space{rspace}) violates VS/CS(0..2) and FS(2,3) space bounds",
                    })
            if rkind == "t" and rspace in {0, 2} and cat is not None:
                space_t_slots.setdefault(rspace, []).append((rslot, cat, line_no))
            elif rkind == "u" and rspace == 1 and ucat is not None:
                space_u_slots.setdefault(rspace, []).append((rslot, ucat, line_no))

        is_cbuf = bool(re.search(r"\b(?:ConstantBuffer|cbuffer)\b", part) or any(m.group(1).lower() == "b" for m in reg_matches))
        for m_vk in vk_matches:
            vk_slot, vk_sp = int(m_vk.group(1)), int(m_vk.group(2))
            if stage_count == 1:
                if (has_vs and vk_sp not in {0, 1}) or (has_fs and vk_sp not in {2, 3}) or (has_cs and vk_sp not in {0, 1, 2}):
                    violations.append({
                        "file": rel_str,
                        "line": line_no,
                        "reason": f"SDL_GPU vk::binding space{vk_sp} violates VS(0,1)/FS(2,3)/CS(0,1,2) layout",
                    })
            elif vk_sp >= 4:
                violations.append({
                    "file": rel_str,
                    "line": line_no,
                    "reason": f"SDL_GPU vk::binding space{vk_sp} violates VS(0,1)/FS(2,3)/CS(0,1,2) layout",
                })
            if not is_cbuf and vk_sp in {0, 2} and cat is not None:
                space_vk_slots.setdefault(vk_sp, []).append((vk_slot, cat, line_no))
            elif not is_cbuf and vk_sp == 1 and ucat is not None:
                space_vk_u_slots.setdefault(vk_sp, []).append((vk_slot, ucat, line_no))

    for lineno, line in enumerate(lines, start=1):
        if PP_DIRECTIVE_RE.match(line):
            continue
        if not stmt_buf:
            stmt_start = lineno
            stmt_in_block = brace_depth > 0
        stmt_buf.append(line)
        joined = " ".join(stmt_buf)
        if ";" in joined or "{" in joined:
            if ";" in joined:
                chunks = joined.split(";")
                for ch in chunks[:-1]:
                    if ch.strip():
                        _inspect_part(ch.strip() + ";", stmt_start, in_block=stmt_in_block)
                tail = chunks[-1].strip()
                if tail and "{" in tail:
                    _inspect_part(tail, stmt_start, in_block=stmt_in_block)
                    stmt_buf.clear()
                elif tail:
                    stmt_buf = [tail]
                    stmt_start = lineno
                    stmt_in_block = brace_depth > 0
                else:
                    stmt_buf.clear()
            else:
                _inspect_part(joined, stmt_start, in_block=stmt_in_block)
                stmt_buf.clear()
        brace_depth = max(0, brace_depth + line.count("{") - line.count("}"))

    for rspace, items in space_t_slots.items():
        sorted_items = sorted(items, key=lambda x: (x[0], x[2]))
        max_cat = -1
        for slot, icat, iline in sorted_items:
            if icat < max_cat:
                violations.append({
                    "file": rel_str,
                    "line": iline,
                    "reason": f"SDL_GPU space{rspace} t{slot} violates sampler -> texture -> buffer declaration/slot order",
                })
                break
            max_cat = icat
        unique_slots = sorted({s for s, _, _ in items})
        if unique_slots != list(range(len(unique_slots))):
            violations.append({
                "file": rel_str,
                "line": sorted_items[0][2],
                "reason": f"SDL_GPU space{rspace} t-slots must be contiguous starting from t0 (got {unique_slots})",
            })

    for vk_sp, items in space_vk_slots.items():
        sorted_vk = sorted(items, key=lambda x: (x[0], x[2]))
        max_cat = -1
        for slot, icat, iline in sorted_vk:
            if icat < max_cat:
                violations.append({
                    "file": rel_str,
                    "line": iline,
                    "reason": f"SDL_GPU space{vk_sp} vk::binding({slot}, {vk_sp}) violates sampler -> texture -> buffer order",
                })
                break
            max_cat = icat
        unique_vk = sorted({s for s, _, _ in items})
        if unique_vk != list(range(len(unique_vk))):
            violations.append({
                "file": rel_str,
                "line": sorted_vk[0][2],
                "reason": f"SDL_GPU space{vk_sp} vk::binding slots must be contiguous starting from 0 (got {unique_vk})",
            })

    for uspace, items in space_u_slots.items():
        sorted_u = sorted(items, key=lambda x: (x[0], x[2]))
        max_ucat = -1
        for slot, ucat_val, iline in sorted_u:
            if ucat_val < max_ucat:
                violations.append({
                    "file": rel_str,
                    "line": iline,
                    "reason": f"SDL_GPU space{uspace} u{slot} violates RWTexture -> RWBuffer declaration/slot order",
                })
                break
            max_ucat = ucat_val
        unique_u = sorted({s for s, _, _ in items})
        if unique_u != list(range(len(unique_u))):
            violations.append({
                "file": rel_str,
                "line": sorted_u[0][2],
                "reason": f"SDL_GPU space{uspace} u-slots must be contiguous starting from u0 (got {unique_u})",
            })

    for vk_sp, items in space_vk_u_slots.items():
        sorted_vk_u = sorted(items, key=lambda x: (x[0], x[2]))
        max_ucat = -1
        for slot, ucat_val, iline in sorted_vk_u:
            if ucat_val < max_ucat:
                violations.append({
                    "file": rel_str,
                    "line": iline,
                    "reason": f"SDL_GPU space{vk_sp} vk::binding({slot}, {vk_sp}) violates RWTexture -> RWBuffer order",
                })
                break
            max_ucat = ucat_val
        unique_vk_u = sorted({s for s, _, _ in items})
        if unique_vk_u != list(range(len(unique_vk_u))):
            violations.append({
                "file": rel_str,
                "line": sorted_vk_u[0][2],
                "reason": f"SDL_GPU space{vk_sp} vk::binding u-slots must be contiguous starting from 0 (got {unique_vk_u})",
            })
    return violations


def _check_slang_hygiene(
    shader_path: Path,
    rel_str: str,
    is_sdl_gpu: bool,
    targets_dxil: bool,
    targets_spirv: bool = True,
) -> list[dict[str, Any]]:
    ext = shader_path.suffix.lower()
    cleaned = _strip_comments_preserve_lines(shader_path.read_text(encoding="utf-8", errors="replace"), ext)
    violations: list[dict[str, Any]] = []
    for lineno, line in enumerate(cleaned.splitlines(), start=1):
        pp = PP_DIRECTIVE_RE.match(line)
        if pp and SPIRV_IDENT_RE.search(pp.group(2)):
            violations.append({
                "file": rel_str,
                "line": lineno,
                "reason": "__spirv__ is undefined in slangc; remove #if defined(__spirv__) guards in .slang/.slangh",
            })
        if is_sdl_gpu and re.search(r"\[?\[\s*vk::push_constant\b", line):
            violations.append({
                "file": rel_str,
                "line": lineno,
                "reason": "[[vk::push_constant]] unsupported under sdl_gpu (use space0..3 uniform/storage buffers)",
            })
    if re.search(r'\[shader\(\s*"node"\s*\)|\[nodelaunch\(', cleaned, re.IGNORECASE):
        violations.append({
            "file": rel_str,
            "line": 1,
            "reason": 'SM 6.8 Work Graphs ([Shader("node")]/[NodeLaunch]) must be authored in HLSL for dxc -T lib_6_8 (unsupported by slangc)',
        })
    if is_sdl_gpu and re.search(
        r'\[shader\(\s*"(?:mesh|amplification|raygeneration|intersection|anyhit|closesthit|miss|callable)"\s*\)\]',
        cleaned,
        re.IGNORECASE,
    ):
        violations.append({
            "file": rel_str,
            "line": 1,
            "reason": "SDL_GPU supports only VS/FS/CS stages (mesh/amplification/raytracing stages unsupported in .slang)",
        })
    if is_sdl_gpu and ext == ".slang":
        violations.extend(
            _check_sdl_gpu_stage_bindings(
                cleaned, ext, rel_str, is_hlsl=False, targets_dxil=targets_dxil, targets_spirv=targets_spirv
            )
        )
    return violations


def _has_valid_exit_ramp(text: str) -> bool:
    """Return True if an ADR contains a non-empty ## Exit Ramp section with real content."""
    stripped_comments = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    m = re.search(r"(?im)^##\s+Exit\s+Ramp\s*$", stripped_comments)
    if not m:
        return False
    after = stripped_comments[m.end():]
    next_heading = re.search(r"(?m)^##\s+", after)
    body = (after[:next_heading.start()] if next_heading else after).strip()
    if not body:
        return False
    non_placeholder = re.sub(r"<[^>\n]+>", "", body)
    meaningful = re.sub(r"(?m)^[-*]?\s*\*\*[^*]+\*\*:?\s*", "", non_placeholder).strip()
    return len(meaningful) >= 12


def _has_legacy_adr(
    profile: dict[str, Any], engine_dir: Path, dedicated_topics: set[str], pattern: re.Pattern[str]
) -> bool:
    allowed_topics = dedicated_topics | {"stack"}
    root_resolved = engine_dir.resolve()
    for adr in profile.get("adrs", []):
        if adr.get("status") != "accepted" or adr.get("topic") not in allowed_topics:
            continue
        adr_rel = adr.get("file", "")
        if not adr_rel:
            continue
        adr_path = (engine_dir / adr_rel).resolve()
        if not adr_path.is_relative_to(root_resolved) or not adr_path.is_file():
            continue
        raw_text = adr_path.read_text(encoding="utf-8", errors="replace")
        if not _has_valid_exit_ramp(raw_text):
            continue
        stripped = re.sub(r"<!--.*?-->", "", raw_text, flags=re.DOTALL)
        stripped = re.sub(r"(?ims)^##\s+Alternatives Considered\b.*?(?=^##\s+|\Z)", "", stripped)
        if pattern.search(stripped):
            return True
    return False


def _detect_hlsl_entries(cleaned_text: str, rel_str: str = "", default_sm: str = "6_6") -> list[tuple[str, str]]:
    """Detect (shader_model, entry_name) across mixed HLSL shader stages and stage-suffixed files."""
    entries: list[tuple[str, str]] = []
    seen_funcs: set[str] = set()
    seen: set[tuple[str, str]] = set()
    low_rel = rel_str.lower()

    def add(model: str, func: str) -> None:
        if (model, func) not in seen:
            seen.add((model, func))
            seen_funcs.add(func)
            entries.append((model, func))

    attr_fn_re = re.compile(
        r"((?:(?:\[\[[^\]]*\]\]|\[[^\]]+\])[\s\r\n]*)+)\b([A-Za-z_][A-Za-z0-9_<>:,\s]*?)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(",
    )
    stage_map = {
        "vertex": f"vs_{default_sm}", "pixel": f"ps_{default_sm}", "fragment": f"ps_{default_sm}",
        "compute": f"cs_{default_sm}", "mesh": "ms_6_6", "amplification": "as_6_6",
        "node": "lib_6_8",
        "raygeneration": "lib_6_6", "closesthit": "lib_6_6", "miss": "lib_6_6",
        "anyhit": "lib_6_6", "intersection": "lib_6_6", "callable": "lib_6_6",
    }
    for m in attr_fn_re.finditer(cleaned_text):
        attrs, func = m.group(1), m.group(3)
        sh = re.search(r'\[shader\(\s*"([A-Za-z]+)"\s*\)\]', attrs, re.IGNORECASE)
        if sh and sh.group(1).lower() in stage_map:
            add(stage_map[sh.group(1).lower()], func)
        elif re.search(r"\[nodelaunch\(", attrs, re.IGNORECASE):
            add("lib_6_8", func)
        elif "[numthreads(" in attrs.lower():
            if "[outputtopology(" in attrs.lower():
                add("ms_6_6", func)
            else:
                body_tail = cleaned_text[m.end() :]
                brace_i = body_tail.find("{")
                fn_body = ""
                if brace_i != -1:
                    depth = 0
                    for idx, c in enumerate(body_tail[brace_i:], start=brace_i):
                        if c == "{":
                            depth += 1
                        elif c == "}":
                            depth -= 1
                            if depth == 0:
                                fn_body = body_tail[brace_i : idx + 1]
                                break
                is_amp = (
                    func in {"ASMain", "as_main"}
                    or low_rel.endswith(".as.hlsl")
                    or bool(re.search(r"\bDispatchMesh\s*\(", fn_body))
                )
                add("as_6_6" if is_amp else f"cs_{default_sm}", func)

    for name, model in (
        ("CSMain", f"cs_{default_sm}"), ("cs_main", f"cs_{default_sm}"),
        ("VSMain", f"vs_{default_sm}"), ("vs_main", f"vs_{default_sm}"),
        ("PSMain", f"ps_{default_sm}"), ("FSMain", f"ps_{default_sm}"), ("ps_main", f"ps_{default_sm}"), ("fs_main", f"ps_{default_sm}"),
        ("MSMain", "ms_6_6"), ("ms_main", "ms_6_6"), ("ASMain", "as_6_6"), ("as_main", "as_6_6"),
    ):
        if name not in seen_funcs and re.search(rf"\b[A-Za-z_][A-Za-z0-9_<>:]*\s+{name}\s*\(", cleaned_text):
            add(model, name)

    suffix_stage = None
    for sfx, mdl in (
        (".vs.hlsl", f"vs_{default_sm}"), (".vert.hlsl", f"vs_{default_sm}"),
        (".ps.hlsl", f"ps_{default_sm}"), (".fs.hlsl", f"ps_{default_sm}"), (".frag.hlsl", f"ps_{default_sm}"),
        (".cs.hlsl", f"cs_{default_sm}"), (".comp.hlsl", f"cs_{default_sm}"),
        (".ms.hlsl", "ms_6_6"), (".as.hlsl", "as_6_6"), (".rt.hlsl", "lib_6_6"),
    ):
        if low_rel.endswith(sfx):
            suffix_stage = mdl
            break
    if suffix_stage and "main" not in seen_funcs and re.search(r"\b[A-Za-z_][A-Za-z0-9_<>:]*\s+main\s*\(", cleaned_text):
        add(suffix_stage, "main")
    return entries


def _select_shader_targets(
    gapi: str, ext: str, target_platforms: list[str] | None = None, tier_anchor: str = "", dx_sm: str = ""
) -> list[tuple[str, list[str]]]:
    plats = {p.lower() for p in (target_platforms or [])}
    gtoks = _gapi_tokens(gapi)
    is_sdl_gpu = "sdl_gpu" in gtoks
    has_vk = bool(gtoks & {"vulkan", "wgpu"}) or is_sdl_gpu
    has_wgpu = bool(gtoks & {"wgpu", "webgpu"})
    has_dx = ("dx12" in gtoks or (is_sdl_gpu and (not plats or bool(plats & {"windows", "console"}))))
    has_mtl = ("metal" in gtoks or (is_sdl_gpu and bool(plats & {"macos", "mobile", "xr"})))
    dx_profile = dx_sm or ("sm_6_0" if is_sdl_gpu else "sm_6_6")
    spv_env = "vulkan1.0" if (is_sdl_gpu or (has_wgpu and "vulkan" not in gtoks)) else "vulkan1.3"
    if ext == ".slang":
        slang_tgts: list[tuple[str, list[str]]] = []
        if has_vk:
            slang_tgts.append(("spirv", ["-target", "spirv", "-fvk-use-scalar-layout"]))
        if has_wgpu:
            slang_tgts.append(("wgsl", ["-target", "wgsl"]))
        if has_dx:
            slang_tgts.append(("dxil", ["-target", "dxil", "-profile", dx_profile]))
        if has_mtl:
            slang_tgts.append(("metal", ["-target", "metal"]))
        return slang_tgts or [("spirv", ["-target", "spirv", "-fvk-use-scalar-layout"])]
    dxc_tgts: list[tuple[str, list[str]]] = []
    if has_dx or not has_vk:
        dxc_tgts.append(("dxil", []))
    if has_vk:
        dxc_tgts.append(("spirv", ["-spirv", f"-fspv-target-env={spv_env}", "-fvk-use-scalar-layout"]))
    return dxc_tgts


def _exec_shader_tool(tool: str, target: str, cmd: list[str], rel_str: str) -> dict[str, Any]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
        return {
            "tool": tool, "target": target, "file": rel_str,
            "status": "pass" if proc.returncode == 0 else "fail",
            "stderr": proc.stderr.strip()[:400],
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "tool": tool, "target": target, "file": rel_str,
            "status": "fail", "stderr": str(exc)[:400],
        }


def _maybe_compile_shader(
    shader_path: Path,
    rel_str: str,
    shader_dir: Path,
    profile: dict[str, Any],
    require_compilers: bool,
    shader_defines: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    runs: list[dict[str, Any]] = []
    hygiene: list[dict[str, Any]] = []
    ext = shader_path.suffix.lower()
    if ext in {".hlsli", ".slangh"}:
        return hygiene, runs
    cleaned = _strip_comments_preserve_lines(shader_path.read_text(encoding="utf-8", errors="replace"), ext)
    gtoks = _gapi_tokens(profile["stack"]["graphics_api"])
    is_sdl_gpu = "sdl_gpu" in gtoks
    platforms = profile.get("target_platforms", [])
    define_flags = [f"-D{d}" for d in (shader_defines or []) if d]

    if ext == ".wgsl":
        naga = shutil.which("naga")
        if not naga:
            runs.append({
                "tool": "naga", "target": "wgsl", "file": rel_str,
                "status": "fail" if require_compilers else "skipped_not_installed",
                "stderr": "naga CLI not found in PATH",
            })
        else:
            runs.append(_exec_shader_tool("naga", "wgsl", [naga, str(shader_path)], rel_str))
    elif ext == ".slang":
        is_module = bool(re.search(r"^\s*(?:export\s+module|implementing)\s+[A-Za-z_]|^\s*module\s+[A-Za-z_]", cleaned, re.MULTILINE))
        slang_entries = re.findall(
            r'\[shader\(\s*"[A-Za-z]+"\s*\)\](?:[\s\r\n]*(?:\[\[[^\]]*\]\]|\[[^\]]+\]))*[\s\r\n]+[A-Za-z_][A-Za-z0-9_<>:,\s]*?\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(',
            cleaned,
            flags=re.IGNORECASE,
        )
        if not slang_entries and "[shader(" not in cleaned.lower():
            if is_module:
                return hygiene, runs
            hygiene.append({"file": rel_str, "line": 1, "reason": "no [shader(...)] entry or module/implementing declaration found for Slang"})
            return hygiene, runs
        if re.search(r'\[shader\(\s*"node"\s*\)|\[nodelaunch\(', cleaned, re.IGNORECASE):
            return hygiene, runs
        targets = _select_shader_targets(profile["stack"]["graphics_api"], ".slang", platforms, profile.get("tier_anchor", ""))
        slangc = shutil.which("slangc")
        if not slangc:
            for tgt_name, _ in targets:
                runs.append({
                    "tool": "slangc", "target": tgt_name, "file": rel_str,
                    "status": "fail" if require_compilers else "skipped_not_installed",
                    "stderr": "slangc not found in PATH",
                })
        else:
            entries_or_none = slang_entries or [""]
            multi_entry = len(entries_or_none) > 1
            with tempfile.TemporaryDirectory() as tmp:
                for idx, func in enumerate(entries_or_none):
                    for tgt_name, flags in targets:
                        out_bin = Path(tmp) / f"out_{idx}.{tgt_name}"
                        entry_flags = ["-entry", func] if func else []
                        tgt_label = f"{tgt_name}:{func}" if (multi_entry and func) else tgt_name
                        cmd = [
                            slangc, str(shader_path), "-I", str(shader_dir),
                            "-warnings-as-errors", "all", *define_flags, *flags, *entry_flags, "-o", str(out_bin),
                        ]
                        runs.append(_exec_shader_tool("slangc", tgt_label, cmd, rel_str))
    elif ext == ".hlsl":
        tier = profile.get("tier_anchor", "")
        default_sm = "6_0" if is_sdl_gpu else "6_6"
        entries = _detect_hlsl_entries(cleaned, rel_str, default_sm=default_sm)
        if not entries:
            hygiene.append({"file": rel_str, "line": 1, "reason": "no detectable HLSL stage/entry point for dxc compilation"})
            return hygiene, runs
        targets = _select_shader_targets(profile["stack"]["graphics_api"], ".hlsl", platforms, tier)
        dedup_entries: list[tuple[str, str]] = []
        seen_lib_models: set[str] = set()
        for model, entry in entries:
            if model.startswith("lib_"):
                if model in seen_lib_models:
                    continue
                seen_lib_models.add(model)
            dedup_entries.append((model, entry))
        if is_sdl_gpu and any(m.startswith(("lib_", "ms_", "as_")) for m, _ in dedup_entries):
            return hygiene, runs
        if any(m == "lib_6_8" for m, _ in dedup_entries) and "dx12" not in gtoks:
            return hygiene, runs
        dxc = shutil.which("dxc")
        if not dxc:
            for model, _ in dedup_entries:
                for tgt_name, _ in targets:
                    if model == "lib_6_8" and tgt_name == "spirv":
                        continue
                    runs.append({
                        "tool": "dxc", "target": f"{tgt_name}_{model}", "file": rel_str,
                        "status": "fail" if require_compilers else "skipped_not_installed",
                        "stderr": "dxc not found in PATH",
                    })
            return hygiene, runs
        with tempfile.TemporaryDirectory() as tmp:
            for model, entry in dedup_entries:
                for tgt_name, flags in targets:
                    if model == "lib_6_8" and tgt_name == "spirv":
                        continue
                    out_bin = Path(tmp) / f"{tgt_name}_{model}_{entry}.bin"
                    entry_flags = [] if model.startswith("lib_") else ["-E", entry]
                    cmd = [dxc, *flags, "-T", model, *entry_flags, "-WX", *define_flags, "-I", str(shader_dir), "-Fo", str(out_bin), str(shader_path)]
                    runs.append(_exec_shader_tool("dxc", f"{tgt_name}_{model}", cmd, rel_str))
    return hygiene, runs


def run_shader_check(
    shader_dir: Path,
    engine_dir: Path,
    profile: dict[str, Any],
    compile_shaders: bool,
    require_compilers: bool,
    shader_defines: list[str] | None = None,
) -> dict[str, Any]:
    shader_lang = profile["stack"]["shader_language"].strip().lower()
    allow_raw_glsl = bool(LEGACY_SHADER_DECL_RE.search(shader_lang)) and _has_legacy_adr(
        profile, engine_dir, {"rendering"}, LEGACY_SHADER_DECL_RE
    )

    if not shader_dir.is_dir():
        if shader_lang == "none":
            return {"status": "not_applicable", "files_scanned": 0, "hygiene_violations": [], "compiler_runs": []}
        return {"status": "fail", "files_scanned": 0, "hygiene_violations": [{
            "file": str(shader_dir), "line": 1, "reason": f"shader directory not found for shader_language='{shader_lang}'",
        }], "compiler_runs": []}

    shader_files = [
        p for p in sorted(shader_dir.rglob("*"))
        if p.is_file()
        and p.suffix.lower() in SHADER_EXTS
        and not any(part.lower() in SKIP_SUBDIRS for part in p.relative_to(shader_dir).parts[:-1])
    ]
    if not shader_files:
        if shader_lang == "none":
            return {"status": "not_applicable", "files_scanned": 0, "hygiene_violations": [], "compiler_runs": []}
        return {"status": "fail", "files_scanned": 0, "hygiene_violations": [{
            "file": str(shader_dir), "line": 1, "reason": f"no shader files found in {shader_dir} for shader_language='{shader_lang}'",
        }], "compiler_runs": []}

    gtoks = _gapi_tokens(profile["stack"]["graphics_api"])
    is_sdl_gpu = "sdl_gpu" in gtoks
    slang_tgts = _select_shader_targets(profile["stack"]["graphics_api"], ".slang", profile.get("target_platforms", []))
    slang_dxil = any(t == "dxil" for t, _ in slang_tgts)
    slang_spirv = any(t == "spirv" for t, _ in slang_tgts)
    violations: list[dict[str, Any]] = []
    compiler_runs: list[dict[str, Any]] = []
    has_implementing_slang = False
    for spath in shader_files:
        rel_str = str(spath.relative_to(shader_dir).as_posix())
        ext = spath.suffix.lower()
        if shader_lang == "none":
            violations.append({
                "file": rel_str, "line": 1,
                "reason": "unexpected shader file found when stack.shader_language = 'none' (shaderless sdl_renderer)",
            })
            continue
        if ext in RAW_GLSL_EXTS and not allow_raw_glsl:
            violations.append({
                "file": rel_str, "line": 1,
                "reason": "legacy GLSL shader file requires accepted rendering/stack ADR declaring glsl",
            })
        if ext in {".hlsl", ".hlsli"}:
            if shader_lang == "wgsl":
                violations.append({
                    "file": rel_str, "line": 1,
                    "reason": "HLSL shader file is incompatible with shader_language 'wgsl' (author .wgsl or .slang)",
                })
                continue
            violations.extend(_check_hlsl_spirv_guards(spath, rel_str, is_sdl_gpu=is_sdl_gpu))
            if ext == ".hlsl":
                hlsl_cleaned = _strip_comments_preserve_lines(spath.read_text(encoding="utf-8", errors="replace"), ext)
                hlsl_entries = _detect_hlsl_entries(hlsl_cleaned, rel_str, default_sm=("6_0" if is_sdl_gpu else "6_6"))
                if is_sdl_gpu and any(m.startswith(("lib_", "ms_", "as_")) for m, _ in hlsl_entries):
                    violations.append({
                        "file": rel_str, "line": 1,
                        "reason": "SDL_GPU supports only SM 6.0 VS/FS/CS stages (mesh/amplification/RT/Work Graph stages unsupported)",
                    })
                elif any(m == "lib_6_8" for m, _ in hlsl_entries) and "dx12" not in gtoks:
                    violations.append({
                        "file": rel_str, "line": 1,
                        "reason": "SM 6.8 Work Graphs (lib_6_8) require a DX12/DXIL graphics_api target",
                    })
                if is_sdl_gpu:
                    violations.extend(_check_sdl_gpu_stage_bindings(hlsl_cleaned, ext, rel_str, is_hlsl=True, targets_dxil=True, targets_spirv=True))
        elif ext in {".slang", ".slangh"}:
            if ext == ".slang":
                slang_cleaned = _strip_comments_preserve_lines(spath.read_text(encoding="utf-8", errors="replace"), ext)
                if re.search(r"^\s*implementing\s+[A-Za-z_]", slang_cleaned, re.MULTILINE):
                    has_implementing_slang = True
            violations.extend(_check_slang_hygiene(spath, rel_str, is_sdl_gpu=is_sdl_gpu, targets_dxil=slang_dxil, targets_spirv=slang_spirv))
        if compile_shaders:
            extra_hygiene, runs = _maybe_compile_shader(
                spath, rel_str, shader_dir, profile, require_compilers, shader_defines,
            )
            violations.extend(extra_hygiene)
            compiler_runs.extend(runs)

    if compile_shaders and require_compilers and shader_lang != "none" and not compiler_runs and not violations and not has_implementing_slang:
        violations.append({
            "file": str(shader_dir), "line": 1,
            "reason": "no compilable shader entries found under shader_dir (only headers/modules present)",
        })

    failed_compile = any(r["status"] == "fail" for r in compiler_runs)
    status = "fail" if (violations or failed_compile) else "pass"
    return {
        "status": status,
        "files_scanned": len(shader_files),
        "hygiene_violations": violations,
        "compiler_runs": compiler_runs,
    }


def _has_c_abi_ref_leak(lhs: str) -> bool:
    """Detect C++ reference types (&/&&) in C-ABI declarations while ignoring C11 call/bitwise expressions."""
    if re.search(r"\btypedef\b[^;]*&", lhs):
        return True
    # Return-type reference: static inline int& get_ref(void);
    if re.search(
        r"^\s*(?:static\s+|inline\s+|extern\s+|const\s+|volatile\s+|struct\s+|enum\s+|unsigned\s+|signed\s+|long\s+|short\s+)*"
        r"[A-Za-z_][A-Za-z0-9_:*<>]*(?:\s+(?:const|volatile))?\s*&&?\s*[A-Za-z_][A-Za-z0-9_]*\s*\(",
        lhs,
    ):
        return True
    # Struct/variable member ref without open call parens or inside braces: struct Bad { int& r; };
    if re.search(
        r"(?:^|\{|;)\s*(?:mutable\s+|static\s+|extern\s+|const\s+|struct\s+|unsigned\s+|signed\s+|long\s+|short\s+)*"
        r"[A-Za-z_][A-Za-z0-9_:*<>]*(?:\s+(?:const|volatile))?\s*&&?\s*[A-Za-z_][A-Za-z0-9_]*\s*(?:;|\[)",
        lhs,
    ):
        return True
    if re.search(r"\([^)]*\*\s*[A-Za-z_0-9]*\s*\)\s*\([^)]*&[^)]*\)", lhs):
        return True
    # Function prototype parameter list (requires >= 2 header tokens before '(' so call_it(a & b) is never matched)
    m_proto = re.search(
        r"^\s*(?:[A-Za-z_][A-Za-z0-9_:*<>]+\s+)+\**\s*[A-Za-z_][A-Za-z0-9_]*\s*\(([^)]*)\)",
        lhs,
    )
    if m_proto and "&" in m_proto.group(1):
        for param in m_proto.group(1).split(","):
            p = param.strip()
            if "&" in p and re.search(
                r"^(?:(?:const|volatile|struct|enum|unsigned|signed|long|short|\*|[A-Za-z_][A-Za-z0-9_:*<>]*)\s+)*"
                r"[A-Za-z_][A-Za-z0-9_:*<>]*(?:\s+(?:const|volatile))?\s*&&?(?:\s*(?:const\s+)?[A-Za-z_][A-Za-z0-9_]*)?$",
                p,
            ):
                return True
    return False


def run_hygiene_check(
    src_roots: list[Path],
    project_root: Path,
    engine_dir: Path,
    profile: dict[str, Any],
    custom_map: dict[str, str] | None,
) -> tuple[dict[str, Any], list[str]]:
    mods_by_name, seg_to_mod, prefix_to_mod, file_to_mod, unknown_mapped = _build_module_lookup(profile, custom_map)
    editor_mode = profile["capabilities"].get("editor")
    decl_gapi = profile["stack"]["graphics_api"]
    decl_phys = profile["stack"]["physics"]
    decl_legacy_sdl2 = bool(LEGACY_SDL2_DECL_RE.search(profile["stack"].get("windowing", "")))
    decl_modern_physx = bool(MODERN_PHYSX_DECL_RE.search(decl_phys))
    allowed_gapi_fams = {
        fam for fam, pat in LEGACY_GAPI_FAMILIES.items()
        if pat.search(decl_gapi) and _has_legacy_adr(profile, engine_dir, {"rendering"}, pat)
    }
    allowed_phys_fams = {
        fam for fam, pat in LEGACY_PHYS_FAMILIES.items()
        if pat.search(decl_phys) and _has_legacy_adr(profile, engine_dir, {"physics"}, pat)
    }
    allow_legacy_sdl2 = decl_legacy_sdl2 and _has_legacy_adr(profile, engine_dir, {"architecture"}, LEGACY_SDL2_DECL_RE)
    violations: list[dict[str, Any]] = []
    files_scanned = 0

    for src_root in src_roots:
        if not src_root.is_dir():
            violations.append({
                "file": str(src_root), "line": 1, "module": "unknown", "pattern": "missing_dir",
                "reason": f"source directory not found: {src_root}",
            })
            continue

        root_files = 0
        for path in sorted(src_root.rglob("*")):
            ext = path.suffix.lower()
            if not path.is_file() or ext not in SOURCE_EXTS:
                continue
            rel = path.relative_to(src_root)
            if any(part.lower() in SKIP_SUBDIRS for part in rel.parts[:-1]):
                continue
            files_scanned += 1
            root_files += 1
            try:
                proj_rel = path.relative_to(project_root)
            except ValueError:
                proj_rel = rel
            mod_name = _infer_file_module(rel, proj_rel, seg_to_mod, prefix_to_mod, file_to_mod)
            if not mod_name:
                violations.append({
                    "file": str(rel.as_posix()), "line": 1, "module": "unknown",
                    "pattern": "unmapped_module",
                    "reason": "unmapped source path prevents hot-path hygiene check (map via --module-map)",
                })
                continue
            mod_info = mods_by_name[mod_name]
            is_cold_stem = bool(COLD_PATH_STEM_RE.search(_normalize_key(path.stem)))
            is_hot = mod_info.get("hot_path", False) and not is_cold_stem
            is_fiber_l1_to_3 = (profile["capabilities"].get("threading") == "fiber_dag" and 1 <= mod_info.get("layer", 0) <= 3)
            is_l5_abi_header = (editor_mode == "c_abi_external" and mod_info.get("layer") == 5 and ext in HEADER_EXTS)

            raw_text = path.read_text(encoding="utf-8", errors="replace")
            comment_stripped_str, cold_lines = _scan_source(raw_text, ext, strip_strings=False)
            code_only_str, _ = _scan_source(raw_text, ext, strip_strings=True)
            comment_stripped = comment_stripped_str.splitlines()
            code_only_lines = code_only_str.splitlines()
            non_cold_rs = "\n".join(ln for idx, ln in enumerate(code_only_lines, start=1) if idx not in cold_lines) if ext == ".rs" else ""
            has_rust_rwlock = (ext == ".rs" and bool(re.search(r"\bRwLock\b", non_cold_rs)))
            ctrl_paren_depth = 0
            in_enum_decl = False
            proto_buf: list[str] = []
            proto_paren_depth = 0
            proto_start = 1
            proto_amp_line = 0

            for lineno, (c_ln, code_ln) in enumerate(zip(comment_stripped, code_only_lines), start=1):
                line_is_cold = lineno in cold_lines

                if is_fiber_l1_to_3:
                    if (
                        (ext in CPP_EXTS and FIBER_TLS_TRAP_RE.search(code_ln))
                        or (ext == ".rs" and re.search(r"\bthread_local!\s*", code_ln))
                        or (ext == ".zig" and re.search(r"\bthreadlocal\b", code_ln))
                    ):
                        violations.append({
                            "file": str(rel.as_posix()), "line": lineno, "module": mod_name,
                            "pattern": "fiber_tls",
                            "reason": "thread-local storage prohibited in L1..L3 modules under fiber_dag (unsafe across fiber yields; use fiber-local scratch)",
                        })

                if is_hot and not line_is_cold:
                    for pat_name, pat_re, reason in HOT_PATH_TRAPS:
                        if pat_re.search(code_ln):
                            violations.append({
                                "file": str(rel.as_posix()), "line": lineno, "module": mod_name,
                                "pattern": pat_name, "reason": reason,
                            })
                    if ext in CPP_EXTS:
                        for pat_name, pat_re, reason in CPP_HOT_PATH_TRAPS:
                            if pat_re.search(code_ln):
                                violations.append({
                                    "file": str(rel.as_posix()), "line": lineno, "module": mod_name,
                                    "pattern": pat_name, "reason": reason,
                                })
                    elif ext == ".rs":
                        for pat_name, pat_re, reason in RUST_HOT_PATH_TRAPS:
                            if pat_re.search(code_ln):
                                violations.append({
                                    "file": str(rel.as_posix()), "line": lineno, "module": mod_name,
                                    "pattern": pat_name, "reason": reason,
                                })
                        if has_rust_rwlock and RUST_RWLOCK_ACCESS_RE.search(code_ln):
                            violations.append({
                                "file": str(rel.as_posix()), "line": lineno, "module": mod_name,
                                "pattern": "rust_mutex",
                                "reason": "blocking RwLock read/write prohibited on hot_path=true module",
                            })
                    elif ext == ".zig":
                        for pat_name, pat_re, reason in ZIG_HOT_PATH_TRAPS:
                            if pat_re.search(code_ln):
                                violations.append({
                                    "file": str(rel.as_posix()), "line": lineno, "module": mod_name,
                                    "pattern": pat_name, "reason": reason,
                                })
                    elif ext == ".cs":
                        for pat_name, pat_re, reason in CSHARP_HOT_PATH_TRAPS:
                            if pat_re.search(code_ln):
                                violations.append({
                                    "file": str(rel.as_posix()), "line": lineno, "module": mod_name,
                                    "pattern": pat_name, "reason": reason,
                                })

                if is_l5_abi_header:
                    lhs = code_ln.split("=", 1)[0]
                    was_in_ctrl = ctrl_paren_depth > 0
                    opens_ctrl = bool(
                        re.match(
                            r"^\s*(?:(?:}\s*)?else(?:\s+if)?\b|if\b|while\b|for\b|switch\b|_Static_assert\b|static_assert\b)",
                            code_ln,
                        )
                    )
                    if opens_ctrl or was_in_ctrl:
                        ctrl_paren_depth = max(0, ctrl_paren_depth + code_ln.count("(") - code_ln.count(")"))
                    if re.match(r"^\s*enum\b", code_ln) and "{" in code_ln and "}" not in code_ln:
                        in_enum_decl = True
                    skip_ref_ctx = (
                        was_in_ctrl
                        or opens_ctrl
                        or in_enum_decl
                        or bool(re.match(r"^\s*(?:#\s*define\b|return\b|case\b|enum\b)", code_ln))
                    )
                    if in_enum_decl and "}" in code_ln:
                        in_enum_decl = False
                    proto_head = (
                        lhs.split("{", 1)[0]
                        if "{" in lhs and not re.match(r"^\s*(?:struct|union)\b", lhs)
                        else lhs
                    )
                    ref_leak_line: int | None = None
                    if proto_paren_depth > 0:
                        if "&" in proto_head and not proto_amp_line:
                            proto_amp_line = lineno
                        proto_buf.append(proto_head.strip())
                        proto_paren_depth += proto_head.count("(") - proto_head.count(")")
                        if proto_paren_depth <= 0 or ";" in lhs or "{" in lhs:
                            if _has_c_abi_ref_leak(" ".join(proto_buf)):
                                ref_leak_line = proto_amp_line or proto_start
                            proto_buf.clear()
                            proto_paren_depth = 0
                            proto_amp_line = 0
                    elif not skip_ref_ctx:
                        if _has_c_abi_ref_leak(proto_head):
                            ref_leak_line = lineno
                        elif proto_head.count("(") > proto_head.count(")") and ";" not in lhs and "{" not in lhs:
                            proto_buf = [proto_head.strip()]
                            proto_paren_depth = proto_head.count("(") - proto_head.count(")")
                            proto_start = lineno
                            proto_amp_line = lineno if "&" in proto_head else 0
                    if C_ABI_HEADER_TRAP_RE.search(code_ln) or C_ABI_STD_INCLUDE_RE.search(c_ln) or ref_leak_line is not None:
                        violations.append({
                            "file": str(rel.as_posix()), "line": ref_leak_line or lineno, "module": mod_name,
                            "pattern": "c_abi_leak",
                            "reason": "Layer-5 C-ABI header must be strict C11 POD without C++ std headers, std::, refs (&), using/nullptr/constexpr/inheritance, classes, templates, operators, or exceptions",
                        })

                if (LEGACY_GL_TRAP_RE.search(c_ln) and "opengl" not in allowed_gapi_fams) or (
                    LEGACY_DX11_TRAP_RE.search(c_ln) and "dx11" not in allowed_gapi_fams
                ):
                    violations.append({
                        "file": str(rel.as_posix()), "line": lineno, "module": mod_name,
                        "pattern": "legacy_render_api",
                        "reason": "legacy OpenGL/GLAD/DX11 header requires matching graphics_api family in profile.json + accepted rendering/stack ADR with Exit Ramp",
                    })
                if not allow_legacy_sdl2 and LEGACY_SDL2_TRAP_RE.search(c_ln):
                    violations.append({
                        "file": str(rel.as_posix()), "line": lineno, "module": mod_name,
                        "pattern": "legacy_sdl2",
                        "reason": "legacy SDL2 header prohibited when SDL3 is selected (requires explicit ADR)",
                    })
                if (
                    (LEGACY_BULLET_TRAP_RE.search(c_ln) and "bullet" not in allowed_phys_fams)
                    or (LEGACY_BOX2D_V2_TRAP_RE.search(c_ln) and "box2d_v2" not in allowed_phys_fams)
                    or (PHYSX_HEADER_RE.search(c_ln) and not decl_modern_physx and "physx3" not in allowed_phys_fams)
                ):
                    violations.append({
                        "file": str(rel.as_posix()), "line": lineno, "module": mod_name,
                        "pattern": "legacy_physics_api",
                        "reason": "legacy Bullet/Box2Dv2/PhysX3 header requires matching physics family in profile.json (+ ADR with Exit Ramp)",
                    })

        if root_files == 0:
            violations.append({
                "file": str(src_root), "line": 1, "module": "unknown",
                "pattern": "empty_dir", "reason": f"no source files found under {src_root}",
            })

    return {"status": "fail" if (violations or unknown_mapped) else "pass", "files_scanned": files_scanned, "violations": violations}, unknown_mapped


def _split_cmd(cmd_str: str) -> list[str]:
    """Cross-platform command-line tokenizer preserving --flag=\"val with spaces\", empty \"\", and Windows backslashes."""
    tokens: list[str] = []
    cur: list[str] = []
    in_token = False
    in_dq = False
    in_sq = False
    i = 0
    n = len(cmd_str)
    while i < n:
        ch = cmd_str[i]
        if in_dq:
            if ch == "\\" and i + 1 < n and cmd_str[i + 1] == '"':
                cur.append('"')
                i += 2
            elif ch == '"':
                in_dq = False
                i += 1
            else:
                cur.append(ch)
                i += 1
        elif in_sq:
            if ch == "'":
                in_sq = False
            else:
                cur.append(ch)
            i += 1
        else:
            if ch.isspace():
                if in_token:
                    tokens.append("".join(cur))
                    cur.clear()
                    in_token = False
                i += 1
            elif ch == '"':
                in_dq = True
                in_token = True
                i += 1
            elif ch == "'":
                in_sq = True
                in_token = True
                i += 1
            else:
                cur.append(ch)
                in_token = True
                i += 1
    if in_dq or in_sq:
        raise ValueError("unterminated quote in command string")
    if in_token:
        tokens.append("".join(cur))
    return tokens


def run_headless_gates(project_root: Path, profile: dict[str, Any], milestone_id: str, timeout_s: int) -> tuple[dict[str, Any], list[str]]:
    matches = [m for m in profile["milestones"] if m["id"] == milestone_id]
    if not matches:
        return {"status": "fail", "results": []}, [f"milestone '{milestone_id}' not found in profile.json"]
    gates = matches[0].get("headless_gates", [])
    if not gates:
        return {"status": "fail", "results": []}, [f"milestone '{milestone_id}' defines no headless_gates"]

    results: list[dict[str, Any]] = []
    all_ok = True
    for cmd_str in gates:
        if not isinstance(cmd_str, str) or not cmd_str.strip():
            all_ok = False
            results.append({
                "command": "<empty>", "exit_code": 1, "duration_ms": 0,
                "passed": False, "stderr_tail": "empty headless gate command",
            })
            continue
        t0 = time.monotonic()
        try:
            argv = _split_cmd(cmd_str)
            if not argv:
                raise ValueError("empty headless gate command")
            exe_path = None
            cand_path = Path(argv[0])
            if not cand_path.is_absolute():
                rel_candidate = project_root / cand_path
                if rel_candidate.is_file():
                    exe_path = str(rel_candidate)
                elif os.name == "nt" and rel_candidate.suffix.lower() not in {".exe", ".bat", ".cmd", ".com", ".ps1"} and rel_candidate.parent.is_dir():
                    exe_path = shutil.which(rel_candidate.name, path=str(rel_candidate.parent))
            if not exe_path:
                which_sys = shutil.which(argv[0])
                if os.name == "nt" and cand_path.name.lower() in {"python", "python3"} and (
                    not which_sys or "windowsapps" in which_sys.lower()
                ):
                    exe_path = sys.executable
                else:
                    exe_path = which_sys
            if exe_path:
                argv[0] = exe_path
            proc = subprocess.run(
                argv, cwd=str(project_root), capture_output=True, text=True, timeout=timeout_s, check=False,
            )
            exit_code = proc.returncode
            out_parts = [p for p in (proc.stderr.strip(), proc.stdout.strip()) if p]
            combined_out = "\n".join(out_parts)
            stderr_tail = "\n".join(combined_out.splitlines()[-8:])[:400]
            passed = exit_code == 0
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            exit_code = 1
            stderr_tail = str(exc)[:400]
            passed = False
        duration_ms = max(0, int((time.monotonic() - t0) * 1000))
        if not passed:
            all_ok = False
        results.append({
            "command": cmd_str, "exit_code": exit_code, "duration_ms": duration_ms,
            "passed": passed, "stderr_tail": stderr_tail,
        })
    return {"status": "pass" if all_ok else "fail", "results": results}, []


def verify_project(args: argparse.Namespace) -> dict[str, Any]:
    project_root = Path(args.project_root).resolve()
    engine_dir = Path(args.engine_dir).resolve() if args.engine_dir else (project_root / ".engine")
    profile, errors = _load_profile(engine_dir)

    raw_ms = args.milestone if args.milestone is not None else (profile["milestones"][0].get("id", "") if profile and profile.get("milestones") else "M0")
    milestone_id = raw_ms if isinstance(raw_ms, str) and MILESTONE_ID_RE.fullmatch(raw_ms) else "M0"
    if not isinstance(raw_ms, str) or not MILESTONE_ID_RE.fullmatch(raw_ms):
        errors.append(f"invalid milestone_id '{raw_ms}': expected pattern ^M[0-9]+$")
    if args.timeout <= 0:
        errors.append(f"invalid --timeout '{args.timeout}': must be > 0")
    proj_name = (profile.get("project_name") if profile else None) or project_root.name or "unknown"

    receipt: dict[str, Any] = {
        "schema_version": "1.0",
        "project_name": proj_name,
        "milestone_id": milestone_id,
        "verdict": "fail",
        "layer_check": {"status": "not_run", "files_scanned": 0, "violations": []},
        "shader_check": {"status": "not_run", "files_scanned": 0, "hygiene_violations": [], "compiler_runs": []},
        "headless_gates": {"status": "not_run", "results": []},
        "legacy_trap_check": {"status": "not_run", "files_scanned": 0, "violations": []},
        "errors": list(errors),
    }
    if errors or profile is None:
        return receipt

    custom_map: dict[str, str] | None = None
    if args.module_map:
        raw_mm = args.module_map.strip()
        try:
            loaded_map = json.loads(raw_mm) if raw_mm.startswith("{") else json.loads(Path(args.module_map).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            receipt["errors"].append(f"invalid --module-map JSON: {exc}")
            return receipt
        if not isinstance(loaded_map, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in loaded_map.items()):
            receipt["errors"].append("invalid --module-map: JSON root must be a string->string object")
            return receipt
        custom_map = loaded_map

    if args.check_layers:
        layer_dirs = [_resolve_path(project_root, d) for d in (args.check_layers if isinstance(args.check_layers, list) else [args.check_layers])]
        layer_res, mm_errs = run_layer_check(layer_dirs, project_root, profile, custom_map)
        receipt["layer_check"] = layer_res
        for err in mm_errs:
            if err not in receipt["errors"]:
                receipt["errors"].append(err)
    if args.check_shaders:
        receipt["shader_check"] = run_shader_check(
            _resolve_path(project_root, args.check_shaders),
            engine_dir,
            profile,
            args.compile_shaders,
            args.require_shader_compilers,
            getattr(args, "shader_define", None),
        )
    if args.check_hygiene:
        hyg_dirs = [_resolve_path(project_root, d) for d in (args.check_hygiene if isinstance(args.check_hygiene, list) else [args.check_hygiene])]
        hyg_res, mm_errs = run_hygiene_check(hyg_dirs, project_root, engine_dir, profile, custom_map)
        receipt["legacy_trap_check"] = hyg_res
        for err in mm_errs:
            if err not in receipt["errors"]:
                receipt["errors"].append(err)
    if args.run_gates:
        gate_res, gate_errs = run_headless_gates(project_root, profile, milestone_id, args.timeout)
        receipt["headless_gates"] = gate_res
        receipt["errors"].extend(gate_errs)

    statuses = [
        receipt["layer_check"]["status"],
        receipt["shader_check"]["status"],
        receipt["headless_gates"]["status"],
        receipt["legacy_trap_check"]["status"],
    ]
    if all(s == "not_run" for s in statuses):
        receipt["errors"].append("no verification checks selected; pass --check-layers, --check-shaders, --check-hygiene, or --run-gates")
    elif not receipt["errors"] and "fail" not in statuses:
        receipt["verdict"] = "pass"
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Profile-aware milestone verifier for .engine/ projects.")
    parser.add_argument("project_root", help="Target engine repository root (containing .engine/)")
    parser.add_argument("--engine-dir", help="Optional explicit path to .engine directory")
    parser.add_argument("--milestone", help="Milestone ID (e.g. M0, M1)")
    parser.add_argument("--check-layers", nargs="+", metavar="DIR", help="Check source module layer/ABI boundaries under one or more DIRs")
    parser.add_argument("--module-map", metavar="FILE_OR_JSON", help="Optional JSON file path or inline JSON object mapping dirs/files to profile modules")
    parser.add_argument("--check-shaders", metavar="DIR", help="Check HLSL/Slang/WGSL hygiene under DIR (skipped if not applicable)")
    parser.add_argument("--compile-shaders", action="store_true", help="Run available dxc/slangc/naga compilers when applicable")
    parser.add_argument("--shader-define", action="append", default=[], metavar="KEY=VAL", help="Forward -D macro define to dxc/slangc (repeatable)")
    parser.add_argument("--require-shader-compilers", action="store_true", help="Fail if matching shader compiler is absent")
    parser.add_argument("--check-hygiene", nargs="+", metavar="DIR", help="Check hot-path and legacy training-data traps under one or more DIRs")
    parser.add_argument("--run-gates", action="store_true", help="Execute headless_gates for --milestone")
    parser.add_argument("--timeout", type=int, default=60, help="Per-gate timeout seconds (default 60)")
    parser.add_argument("--json", action="store_true", help="Emit JSON verification receipt")
    args = parser.parse_args(argv)

    receipt = verify_project(args)
    if args.json:
        print(json.dumps(receipt, indent=2))
    elif receipt["verdict"] == "pass":
        print(f"PASS: {receipt['project_name']} {receipt['milestone_id']}")
    else:
        print(f"FAIL: {receipt['project_name']} {receipt['milestone_id']}", file=sys.stderr)
        for err in receipt["errors"]:
            print(f"  ERROR: {err}", file=sys.stderr)
        for v in receipt["layer_check"]["violations"]:
            print(f"  LAYER: {v['file']}:{v['line']} {v['reason']}", file=sys.stderr)
        for v in receipt["shader_check"]["hygiene_violations"]:
            print(f"  SHADER: {v['file']}:{v['line']} {v['reason']}", file=sys.stderr)
        for r in receipt["shader_check"]["compiler_runs"]:
            if r["status"] == "fail":
                print(f"  COMPILER ({r['tool']} {r['target']}): {r['file']} {r['stderr']}", file=sys.stderr)
        for v in receipt["legacy_trap_check"]["violations"]:
            print(f"  HYGIENE: {v['file']}:{v['line']} {v['reason']}", file=sys.stderr)
        for r in receipt["headless_gates"]["results"]:
            if not r["passed"]:
                print(f"  GATE FAILED ({r['exit_code']}): {r['command']}", file=sys.stderr)
    return 0 if receipt["verdict"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
