import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
VERIFIER = SCRIPT_DIR / "verify_milestone.py"
RECEIPT_SCHEMA = SCRIPT_DIR.parent / "assets" / "verification-receipt.schema.json"


def _validate_receipt_schema(value, schema, path="receipt"):
    expected = schema.get("type")
    if expected == "object":
        assert isinstance(value, dict), f"{path}: expected dict"
        if schema.get("additionalProperties") is False:
            extra = set(value) - set(schema.get("properties", {}))
            assert not extra, f"{path}: extra fields {extra}"
        for req in schema.get("required", []):
            assert req in value, f"{path}.{req}: missing required field"
        for k, ps in schema.get("properties", {}).items():
            if k in value:
                _validate_receipt_schema(value[k], ps, f"{path}.{k}")
    elif expected == "array":
        assert isinstance(value, list), f"{path}: expected list"
        for idx, item in enumerate(value):
            _validate_receipt_schema(item, schema["items"], f"{path}[{idx}]")
    elif expected == "string":
        assert isinstance(value, str), f"{path}: expected str"
        if "const" in schema:
            assert value == schema["const"], f"{path}: expected {schema['const']}"
        if "enum" in schema:
            assert value in schema["enum"], f"{path}: {value} not in {schema['enum']}"
        if "minLength" in schema:
            assert len(value) >= schema["minLength"], f"{path}: too short"
        if "pattern" in schema:
            assert re.fullmatch(schema["pattern"].lstrip("^").rstrip("$"), value), f"{path}: pattern mismatch {value}"
    elif expected == "integer":
        assert not isinstance(value, bool) and isinstance(value, int), f"{path}: expected int"
        if "minimum" in schema:
            assert value >= schema["minimum"], f"{path}: < {schema['minimum']}"
        if "maximum" in schema:
            assert value <= schema["maximum"], f"{path}: > {schema['maximum']}"
    elif expected == "boolean":
        assert isinstance(value, bool), f"{path}: expected bool"


def _t1_2d_profile(gate_cmd: str) -> dict:
    return {
        "schema_version": "1.0",
        "project_name": "Starlight2D",
        "mode": "greenfield",
        "goal_lens": "ship_game",
        "team": {"size": 1, "timeline_months": 10.0, "experience": "indie"},
        "tier_anchor": "T1_modern_2d",
        "target_platforms": ["windows", "linux"],
        "stack": {
            "language": "c++23",
            "build_system": "cmake",
            "graphics_api": "sdl_renderer",
            "shader_language": "none",
            "windowing": "sdl3",
            "physics": "box2d",
            "audio": "miniaudio",
            "ecs_or_world": "flat_arrays",
            "editor_strategy": "data_hot_reload",
        },
        "capabilities": {
            "dimension": "2d",
            "rendering_pipeline": "sprite_batch",
            "meshlets": False,
            "virtual_shadow_maps": False,
            "rtgi": "none",
            "pbr_materials": False,
            "upscaling_seam": "none",
            "world_scale": "level_load",
            "streaming": False,
            "large_world_coords": False,
            "threading": "worker_pool",
            "physics": "2d_rigid",
            "water_terrain_seam": "none",
            "determinism": "fixed_step",
            "networking": "none",
            "audio": "basic_mixer",
            "editor": "hot_reload_data",
        },
        "budgets": {
            "frame_time_ms": 16.6,
            "sim_hz": 60,
            "ram_mb": 512,
            "vram_mb": 256,
            "streaming_io_mb_s": 0,
            "hot_path_allocs_per_frame": 0,
        },
        "modules": [
            {"name": "core", "layer": 0, "depends_on": [], "owns_capabilities": ["threading", "determinism"], "hot_path": True},
            {"name": "render2d", "layer": 1, "depends_on": ["core"], "owns_capabilities": ["dimension", "rendering_pipeline"], "hot_path": True},
            {"name": "physics", "layer": 2, "depends_on": ["core"], "owns_capabilities": ["physics"], "hot_path": True},
            {"name": "audio", "layer": 2, "depends_on": ["core"], "owns_capabilities": ["audio"], "hot_path": False},
            {"name": "world", "layer": 3, "depends_on": ["core", "physics"], "owns_capabilities": ["world_scale"], "hot_path": True},
            {"name": "runtime_app", "layer": 4, "depends_on": ["core", "render2d", "physics", "audio", "world"], "owns_capabilities": ["editor"], "hot_path": False},
        ],
        "milestones": [
            {
                "id": "M0",
                "title": "Core fixed-step loop and sprite smoke",
                "delivers_capabilities": ["threading", "determinism", "dimension", "rendering_pipeline", "physics", "world_scale", "audio", "editor"],
                "headless_gates": [gate_cmd],
                "non_goals": ["3d", "streaming"],
            }
        ],
        "adrs": [],
    }


def _t3_aaa_profile(gate_cmd: str, language: str = "c++23") -> dict:
    p = {
        "schema_version": "1.0",
        "project_name": "Vanguard3D",
        "mode": "greenfield",
        "goal_lens": "ship_game",
        "team": {"size": 12, "timeline_months": 24.0, "experience": "studio"},
        "tier_anchor": "T3_2027_3d_aaa",
        "target_platforms": ["windows", "linux"],
        "stack": {
            "language": language,
            "build_system": "cmake" if language.startswith("c++") else "cargo",
            "graphics_api": "vulkan" if language.startswith("c++") else "wgpu",
            "shader_language": "hlsl",
            "windowing": "sdl3",
            "physics": "jolt",
            "audio": "miniaudio",
            "ecs_or_world": "archetype_ecs",
            "editor_strategy": "out_of_process_c_abi",
        },
        "capabilities": {
            "dimension": "3d",
            "rendering_pipeline": "gpu_driven_visbuffer",
            "meshlets": True,
            "virtual_shadow_maps": True,
            "rtgi": "none",
            "pbr_materials": True,
            "upscaling_seam": "taa",
            "world_scale": "chunked",
            "streaming": False,
            "large_world_coords": False,
            "threading": "fiber_dag",
            "physics": "3d_rigid",
            "water_terrain_seam": "none",
            "determinism": "fixed_step",
            "networking": "none",
            "audio": "spatial_bus",
            "editor": "c_abi_external",
        },
        "budgets": {
            "frame_time_ms": 8.33,
            "sim_hz": 60,
            "ram_mb": 4096,
            "vram_mb": 4096,
            "streaming_io_mb_s": 0,
            "hot_path_allocs_per_frame": 0,
        },
        "modules": [
            {"name": "core", "layer": 0, "depends_on": [], "owns_capabilities": ["threading", "determinism"], "hot_path": True},
            {"name": "rhi", "layer": 1, "depends_on": ["core"], "owns_capabilities": ["dimension", "rendering_pipeline", "meshlets"], "hot_path": True},
            {"name": "render_features", "layer": 2, "depends_on": ["core", "rhi"], "owns_capabilities": ["virtual_shadow_maps", "pbr_materials", "upscaling_seam"], "hot_path": True},
            {"name": "physics", "layer": 2, "depends_on": ["core"], "owns_capabilities": ["physics"], "hot_path": True},
            {"name": "audio", "layer": 2, "depends_on": ["core"], "owns_capabilities": ["audio"], "hot_path": False},
            {"name": "world", "layer": 3, "depends_on": ["core", "physics"], "owns_capabilities": ["world_scale"], "hot_path": True},
            {"name": "runtime_app", "layer": 4, "depends_on": ["core", "rhi", "render_features", "physics", "audio", "world"], "owns_capabilities": [], "hot_path": False},
            {"name": "editor_abi", "layer": 5, "depends_on": ["runtime_app"], "owns_capabilities": [], "hot_path": False},
            {"name": "editor_shell", "layer": 6, "depends_on": ["editor_abi"], "owns_capabilities": ["editor"], "hot_path": False},
        ],
        "milestones": [
            {
                "id": "M0",
                "title": "VisBuffer + ABI vertical slice",
                "delivers_capabilities": [
                    "threading", "determinism", "dimension", "rendering_pipeline", "meshlets",
                    "virtual_shadow_maps", "pbr_materials", "upscaling_seam", "physics",
                    "world_scale", "audio", "editor",
                ],
                "headless_gates": [gate_cmd],
                "non_goals": ["rtgi", "streaming"],
            }
        ],
        "adrs": [],
    }
    return p


def _write_project(root: Path, profile: dict, files: dict[str, str] | None = None) -> Path:
    eng = root / ".engine"
    eng.mkdir(parents=True, exist_ok=True)
    (eng / "profile.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    (eng / "architecture.md").write_text("# Architecture\n\nModule laws.\n", encoding="utf-8")
    (eng / "roadmap.md").write_text("# Roadmap\n\nMilestones.\n", encoding="utf-8")
    for rel, content in (files or {}).items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


class VerifyMilestoneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.receipt_schema = json.loads(RECEIPT_SCHEMA.read_text(encoding="utf-8"))

    def _run_verifier(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(VERIFIER), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def _parse_receipt(self, proc: subprocess.CompletedProcess[str]) -> dict:
        payload = json.loads(proc.stdout)
        _validate_receipt_schema(payload, self.receipt_schema)
        return payload

    def test_2d_sdl_renderer_passes_without_shaders_or_vulkan(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
        profile = _t1_2d_profile(pass_cmd)
        files = {
            "src/core/clock.hpp": "#pragma once\n",
            "src/render2d/sprite_batch.cpp": '#include "core/clock.hpp"\n',
            "src/physics/world2d.cpp": '#include "core/clock.hpp"\n',
            "src/world/level.cpp": '#include "core/clock.hpp"\n#include "physics/world2d.cpp"\n',
            "src/runtime_app/main.cpp": '#include "render2d/sprite_batch.cpp"\n#include "world/level.cpp"\n',
        }
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(Path(tmp), profile, files)
            proc = self._run_verifier([
                str(proj),
                "--milestone", "M0",
                "--check-layers", "src",
                "--check-shaders", "shaders",
                "--check-hygiene", "src",
                "--run-gates",
                "--json",
            ])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["verdict"], "pass")
            self.assertEqual(receipt["layer_check"]["status"], "pass")
            self.assertEqual(receipt["shader_check"]["status"], "not_applicable")
            self.assertEqual(receipt["headless_gates"]["status"], "pass")
            self.assertTrue(receipt["headless_gates"]["results"][0]["passed"])

    def test_cpp_upward_include_fails_but_commented_include_passes(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t1_2d_profile(pass_cmd),
                {
                    "src/render2d/bad.cpp": '#include "core/clock.hpp"\n#include "world/entity.hpp"\n',
                    "src/world/entity.hpp": "#pragma once\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["verdict"], "fail")
            self.assertEqual(receipt["layer_check"]["status"], "fail")
            v = receipt["layer_check"]["violations"][0]
            self.assertEqual(v["from_module"], "render2d")
            self.assertEqual(v["to_module"], "world")
            self.assertEqual(v["line"], 2)

        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t1_2d_profile(pass_cmd),
                {
                    "src/render2d/ok.cpp": '// #include "world/entity.hpp"\n/* #include "world/entity.hpp" */\n#include "core/clock.hpp"\n',
                    "src/world/entity.hpp": "#pragma once\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["layer_check"]["violations"], [])

    def test_multi_language_rust_zig_csharp_and_editor_abi_isolation(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
        # Rust upward use
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t3_aaa_profile(pass_cmd, language="rust"),
                {
                    "crates/rhi/src/lib.rs": "use core::Arena;\nuse world::EntityState;\n",
                    "crates/world/src/lib.rs": "pub struct EntityState;\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "crates", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["layer_check"]["violations"][0]["from_module"], "rhi")
            self.assertEqual(receipt["layer_check"]["violations"][0]["to_module"], "world")
            self.assertEqual(receipt["layer_check"]["violations"][0]["line"], 2)

        # Zig upward @import
        with tempfile.TemporaryDirectory() as tmp:
            p_zig = _t1_2d_profile(pass_cmd)
            p_zig["stack"]["language"] = "zig"
            proj = _write_project(
                Path(tmp),
                p_zig,
                {
                    "src/core/mem.zig": 'const std = @import("std");\nconst w = @import("../world/sim.zig");\n',
                    "src/world/sim.zig": "pub const tick = 1;\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["layer_check"]["violations"][0]["from_module"], "core")
            self.assertEqual(receipt["layer_check"]["violations"][0]["to_module"], "world")
            self.assertEqual(receipt["layer_check"]["violations"][0]["line"], 2)

        # C# layer-6 editor_shell bypassing layer-5 editor_abi to layer-3 world
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t3_aaa_profile(pass_cmd),
                {
                    "src/editor_abi/bridge.cpp": '#include "runtime_app/entry.hpp"\n',
                    "src/editor_shell/Panel.cs": "using Engine.Editor_Abi;\nusing Engine.World;\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["layer_check"]["violations"][0]["from_module"], "editor_shell")
            self.assertEqual(receipt["layer_check"]["violations"][0]["to_module"], "world")

    def test_detects_cross_module_source_cycle_and_supports_module_map(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
        # Same-layer modules audio (L2) and physics (L2) form source cycle even if profile omits cycle
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t1_2d_profile(pass_cmd),
                {
                    "libs/snd/mixer.cpp": '#include "phys/body.hpp"\n',
                    "libs/phys/body.hpp": '#include "snd/mixer.hpp"\n',
                },
            )
            map_file = Path(tmp) / "modmap.json"
            map_file.write_text(json.dumps({"snd": "audio", "phys": "physics"}), encoding="utf-8")
            proc = self._run_verifier([
                str(proj), "--milestone", "M0",
                "--check-layers", "libs", "--module-map", str(map_file), "--json",
            ])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["layer_check"]["status"], "fail")

    def test_hlsl_spirv_guard_detection(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
        # Unguarded [[vk::...]] fails; #else branch fails
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t3_aaa_profile(pass_cmd),
                {
                    "shaders/unguarded.hlsl": "struct Push { uint id; };\n[[vk::push_constant]] Push g_push;\n",
                    "shaders/bad_else.hlsl": "#if defined(__spirv__)\n#define OK 1\n#else\n[[vk::binding(0, 1)]] Texture2D g_tex;\n#endif\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["shader_check"]["status"], "fail")
            self.assertEqual(len(receipt["shader_check"]["hygiene_violations"]), 2)
            lines = {Path(v["file"]).name: v["line"] for v in receipt["shader_check"]["hygiene_violations"]}
            self.assertEqual(lines["unguarded.hlsl"], 2)
            self.assertEqual(lines["bad_else.hlsl"], 4)

        # Guarded inside #if defined(__spirv__) and commented attribute both pass
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t3_aaa_profile(pass_cmd),
                {
                    "shaders/good.hlsl": (
                        "// [[vk::binding(99, 0)]] commented out\n"
                        "#if defined(__spirv__)\n"
                        "[[vk::push_constant]] struct { uint id; } g_push;\n"
                        "#endif\n"
                    )
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["shader_check"]["status"], "pass")
            self.assertEqual(receipt["shader_check"]["hygiene_violations"], [])

    def test_hygiene_checks_hot_path_and_legacy_traps(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
        # std::shared_ptr + std::mutex in hot_path=True fails, cold path passes; GL/Bullet fails without ADR, passes with ADR
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t1_2d_profile(pass_cmd),
                {
                    "src/runtime_app/app.cpp": "std::shared_ptr<int> ui_state;\nstd::mutex log_mtx;\n",
                    "src/world/sim.cpp": "std::shared_ptr<Entity> e;\n#include <btBulletDynamicsCommon.h>\n",
                    "src/render2d/gl.cpp": "#include <GL/glew.h>\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["legacy_trap_check"]["status"], "fail")
            files = {Path(v["file"]).name for v in receipt["legacy_trap_check"]["violations"]}
            self.assertEqual(files, {"sim.cpp", "gl.cpp"})

        # With accepted ADRs + legacy stack declaration in profile.json -> pass
        with tempfile.TemporaryDirectory() as tmp:
            p_adr = _t1_2d_profile(pass_cmd)
            p_adr["stack"]["graphics_api"] = "opengl"
            p_adr["stack"]["physics"] = "bullet"
            p_adr["adrs"] = [
                {"id": "ADR-0001", "file": "adrs/0001-legacy-gl.md", "status": "accepted", "topic": "rendering"},
                {"id": "ADR-0002", "file": "adrs/0002-legacy-bullet.md", "status": "accepted", "topic": "physics"},
            ]
            proj = _write_project(
                Path(tmp),
                p_adr,
                {
                    ".engine/adrs/0001-legacy-gl.md": "# ADR-0001\nUse OpenGL legacy profile.\n## Exit Ramp\nMigrate to SDL_GPU when GLES drops.\n",
                    ".engine/adrs/0002-legacy-bullet.md": "# ADR-0002\n\n## Exit Ramp\nSwap Bullet behind physics layer.\n",
                    "src/world/sim.cpp": "#include <btBulletDynamicsCommon.h>\n",
                    "src/render2d/gl.cpp": "#include <GL/glew.h>\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["legacy_trap_check"]["status"], "pass")

    def test_gate_failure_missing_milestone_and_nan_profile_fail(self) -> None:
        fail_cmd = f'"{sys.executable}" -c "import sys; print(\'boom\', file=sys.stderr); sys.exit(2)"'
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(Path(tmp), _t1_2d_profile(fail_cmd))
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--run-gates", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["verdict"], "fail")
            self.assertEqual(receipt["headless_gates"]["status"], "fail")
            self.assertEqual(receipt["headless_gates"]["results"][0]["exit_code"], 2)
            self.assertIn("boom", receipt["headless_gates"]["results"][0]["stderr_tail"])

            proc_missing = self._run_verifier([str(proj), "--milestone", "M99", "--run-gates", "--json"])
            self.assertEqual(proc_missing.returncode, 1)
            receipt_m = self._parse_receipt(proc_missing)
            self.assertEqual(receipt_m["verdict"], "fail")

            prof_file = proj / ".engine" / "profile.json"
            prof_file.write_text(prof_file.read_text(encoding="utf-8").replace("16.6", "NaN"), encoding="utf-8")
            proc_nan = self._run_verifier([str(proj), "--milestone", "M0", "--json"])
            self.assertEqual(proc_nan.returncode, 1)

    def test_p1_rust_stack_adr_never_bypasses_legacy_checks_and_expanded_legacy_traps(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
        p = _t3_aaa_profile(pass_cmd, language="rust")
        p["adrs"] = [{"id": "ADR-0001", "file": "adrs/0001-rust-wgpu.md", "status": "accepted", "topic": "stack"}]
        files = {
            ".engine/adrs/0001-rust-wgpu.md": "# ADR-0001\n\n## Exit Ramp\nSwap wgpu backend.\n",
            "src/rhi/legacy.cpp": "#include <glad/gl.h>\n#include <GL/gl.h>\n",
            "src/physics/old.cpp": "#include <Box2D/Box2D.h>\n#include <PxPhysicsAPI.h>\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(Path(tmp), p, files)
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(len(receipt["legacy_trap_check"]["violations"]), 4)

    def test_p1_hlsl_bypass_guards_wgsl_empty_shaders_and_raw_glsl(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
        bypass_cases = {
            "else_dx12.hlsl": "#ifdef DX12\nfloat x;\n#else\n[[vk::push_constant]] uint g;\n#endif\n",
            "or_expr.hlsl": "#if defined(__spirv__) || defined(DX12)\n[[vk::binding(0, 0)]] Buffer<uint> b;\n#endif\n",
            "not_no_parens.hlsl": "#if !defined __spirv__\n[[vk::binding(1, 0)]] Buffer<uint> b;\n#endif\n",
            "space_bracket.hlsl": "[[ vk::binding(2, 0) ]] Buffer<uint> b;\n",
        }
        for fname, content in bypass_cases.items():
            with self.subTest(case=fname), tempfile.TemporaryDirectory() as tmp:
                proj = _write_project(Path(tmp), _t3_aaa_profile(pass_cmd), {f"shaders/{fname}": content})
                proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
                self.assertEqual(proc.returncode, 1, f"{fname} should fail guard check")
                receipt = self._parse_receipt(proc)
                self.assertGreaterEqual(len(receipt["shader_check"]["hygiene_violations"]), 1)

        # Positive #ifndef __spirv__ ... #else branch MUST pass
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t3_aaa_profile(pass_cmd),
                {"shaders/ifndef_else.hlsl": "#ifndef __spirv__\n#else\n[[vk::binding(0, 0)]] Buffer<uint> b;\n#endif\n"},
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)

        # Raw GLSL rejected without ADR; empty shaders/ fails when shader_language != 'none'
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(Path(tmp), _t3_aaa_profile(pass_cmd), {"shaders/tri.vert": "#version 450\nvoid main(){}\n"})
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc.returncode, 1)

        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(Path(tmp), _t3_aaa_profile(pass_cmd))
            (proj / "shaders").mkdir()
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc.returncode, 1)

        # WGSL with missing naga under --require-shader-compilers fails
        from unittest import mock
        import verify_milestone as vm
        with tempfile.TemporaryDirectory() as tmp:
            p_wgsl = _t3_aaa_profile(pass_cmd)
            p_wgsl["stack"]["shader_language"] = "wgsl"
            p_wgsl["stack"]["graphics_api"] = "wgpu"
            proj = _write_project(Path(tmp), p_wgsl, {"shaders/quad.wgsl": "@vertex fn vs() -> @builtin(position) vec4<f32> { return vec4<f32>(0.0); }\n"})
            orig_which = vm.shutil.which
            with mock.patch.object(vm.shutil, "which", side_effect=lambda name: None if name == "naga" else orig_which(name)):
                args = vm.argparse.Namespace(
                    project_root=str(proj), engine_dir=None, milestone="M0",
                    check_layers=None, module_map=None, check_shaders="shaders",
                    compile_shaders=True, require_shader_compilers=True,
                    check_hygiene=None, run_gates=False, timeout=10, json=True,
                )
                receipt = vm.verify_project(args)
                _validate_receipt_schema(receipt, self.receipt_schema)
                self.assertEqual(receipt["verdict"], "fail")
                self.assertEqual(receipt["shader_check"]["compiler_runs"][0]["tool"], "naga")

    def test_p1_rust_lifetimes_csharp_system_io_zig_bare_import_and_prefix_module_map(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
        # Rust lifetimes around block comment + pub(crate) use {core, physics}
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t3_aaa_profile(pass_cmd, language="rust"),
                {
                    "crates/rhi/src/lib.rs": "fn a<'x>() {}\n/* use world::Secret; */\nfn b<'y>() {}\nuse crate::core::Arena;\n",
                    "crates/rhi/src/bad_brace.rs": "pub(crate) use crate::{core, world};\n",
                    "crates/core/src/lib.rs": "pub struct Arena;\n",
                    "crates/world/src/lib.rs": "pub struct Secret;\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "crates", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(len(receipt["layer_check"]["violations"]), 1)
            self.assertIn("bad_brace.rs", receipt["layer_check"]["violations"][0]["file"])

        # C# 'using System.IO;' MUST pass even when an 'io' L1 module exists
        with tempfile.TemporaryDirectory() as tmp:
            p_cs = _t3_aaa_profile(pass_cmd)
            p_cs["modules"].append({"name": "io", "layer": 1, "depends_on": ["core"], "owns_capabilities": [], "hot_path": False})
            proj = _write_project(
                Path(tmp),
                p_cs,
                {
                    "src/editor_abi/bridge.cpp": '#include "runtime_app/main.hpp"\n',
                    "src/editor_shell/Panel.cs": "using System.IO;\nusing Engine.Editor_Abi;\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)

        # Bare Zig @import("world") caught; @import("std") passes; undeclared runtime dep (world -> render2d) caught
        with tempfile.TemporaryDirectory() as tmp:
            p_zig = _t1_2d_profile(pass_cmd)
            p_zig["stack"]["language"] = "zig"
            proj = _write_project(
                Path(tmp),
                p_zig,
                {
                    "src/core/bad.zig": 'const std = @import("std");\nconst w = @import("world");\n',
                    "src/world/undecl.cpp": '#include "render2d/sprite.hpp"\n',
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(len(receipt["layer_check"]["violations"]), 2)

        # Multi-segment --module-map "libs/gfx": "rhi" + failure on 0 mapped files
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t3_aaa_profile(pass_cmd),
                {
                    "libs/gfx/dev.cpp": '#include "world/entity.hpp"\n',
                    "unknown_dir/orphan.cpp": "int x = 1;\n",
                },
            )
            map_file = Path(tmp) / "m.json"
            map_file.write_text(json.dumps({"libs/gfx": "rhi"}), encoding="utf-8")
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "libs", "--module-map", str(map_file), "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["layer_check"]["violations"][0]["from_module"], "rhi")

            proc_unmapped = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "unknown_dir", "--json"])
            self.assertEqual(proc_unmapped.returncode, 1)
            receipt_u = self._parse_receipt(proc_unmapped)
            self.assertIn("--module-map", receipt_u["layer_check"]["violations"][0]["reason"])

    def test_p1_zero_flags_fails_invalid_args_and_cross_platform_split_cmd(self) -> None:
        import verify_milestone as vm
        self.assertEqual(
            vm._split_cmd(r'"C:\Program Files\Python\python.exe" --flag="val with spaces" -c "ok \"quoted\""'),
            [r"C:\Program Files\Python\python.exe", "--flag=val with spaces", "-c", 'ok "quoted"'],
        )
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(Path(tmp), _t1_2d_profile(pass_cmd))
            proc_zero = self._run_verifier([str(proj), "--milestone", "M0", "--json"])
            self.assertEqual(proc_zero.returncode, 1)
            receipt = self._parse_receipt(proc_zero)
            self.assertEqual(receipt["verdict"], "fail")
            self.assertIn("no verification checks selected", receipt["errors"][0])

            proc_bad_ms = self._run_verifier([str(proj), "--milestone", "bad_id", "--run-gates", "--json"])
            self.assertEqual(proc_bad_ms.returncode, 1)
            receipt_bad = self._parse_receipt(proc_bad_ms)
            self.assertEqual(receipt_bad["milestone_id"], "M0")

            bad_map = Path(tmp) / "badmap.json"
            bad_map.write_text("[]", encoding="utf-8")
            proc_bad_map = self._run_verifier([str(proj), "--check-layers", "src", "--module-map", str(bad_map), "--json"])
            self.assertEqual(proc_bad_map.returncode, 1)
            self._parse_receipt(proc_bad_map)

    def test_r2_p1_partial_unmapped_dirs_compound_hlsl_and_compile_shaders_paths(self) -> None:
        from unittest import mock
        import verify_milestone as vm

        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'

        # P1 #2: Partial unmapped dir alongside mapped dir MUST fail BOTH --check-layers and --check-hygiene
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t1_2d_profile(pass_cmd),
                {
                    "src/core/ok.cpp": "#pragma once\n",
                    "src/renderer_typo/bad.cpp": '#include "world/leak.hpp"\nstd::shared_ptr<int> x;\n',
                },
            )
            proc = self._run_verifier([
                str(proj), "--milestone", "M0", "--check-layers", "src", "--check-hygiene", "src", "--json",
            ])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["layer_check"]["status"], "fail")
            self.assertEqual(receipt["legacy_trap_check"]["status"], "fail")

        # P1 #3: Compound #if defined(DX12_FEAT) && !defined(__spirv__) ... #else [[vk::...]] MUST fail!
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t3_aaa_profile(pass_cmd),
                {
                    "shaders/compound_else.hlsl": (
                        "#if defined(DX12_FEAT) && !defined(__spirv__)\n"
                        "float f;\n"
                        "#else\n"
                        "[[vk::push_constant]] uint g;\n"
                        "#endif\n"
                    )
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(receipt["shader_check"]["status"], "fail")

        # P1 #1: Struct-returning HLSL VSMain + .hlsli + Slang module + dual targets via mocked dxc/slangc
        with tempfile.TemporaryDirectory() as tmp:
            p_dual = _t3_aaa_profile(pass_cmd)
            p_dual["stack"]["graphics_api"] = "vulkan + dx12"
            proj = _write_project(
                Path(tmp),
                p_dual,
                {
                    "shaders/common.hlsli": "// header\n",
                    "shaders/tri.hlsl": "struct VSOut { float4 pos : SV_Position; };\nVSOut VSMain(uint id : SV_VertexID) { VSOut o; return o; }\n",
                    "shaders/shared.slang": "module shared;\npublic float3 shade() { return float3(1.0); }\n",
                    "shaders/main.slang": 'import shared;\n[shader("fragment")] float4 fragMain() : SV_Target { return float4(shade(), 1.0); }\n',
                },
            )
            calls: list[list[str]] = []

            def fake_run(cmd, **_kwargs):
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with mock.patch.object(vm.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}" if name in {"dxc", "slangc"} else None), \
                 mock.patch.object(vm.subprocess, "run", side_effect=fake_run):
                args = vm.argparse.Namespace(
                    project_root=str(proj), engine_dir=None, milestone="M0",
                    check_layers=None, module_map=None, check_shaders="shaders",
                    compile_shaders=True, require_shader_compilers=True,
                    check_hygiene=None, run_gates=False, timeout=10, json=True,
                )
                receipt = vm.verify_project(args)
                _validate_receipt_schema(receipt, self.receipt_schema)
                self.assertEqual(receipt["verdict"], "pass", receipt)
                self.assertEqual(receipt["shader_check"]["hygiene_violations"], [])
                targets_compiled = {(r["tool"], r["target"]) for r in receipt["shader_check"]["compiler_runs"]}
                self.assertIn(("dxc", "dxil_vs_6_6"), targets_compiled)
                self.assertIn(("dxc", "spirv_vs_6_6"), targets_compiled)
                self.assertIn(("slangc", "spirv"), targets_compiled)
                self.assertIn(("slangc", "dxil"), targets_compiled)

        # P2 #5 & #6 & #7: multiline Rust use/super, C# alias, Zig .zig file, PhysX5 vs PhysX3, --timeout<=0
        with tempfile.TemporaryDirectory() as tmp:
            p_p2 = _t3_aaa_profile(pass_cmd, language="rust")
            p_p2["stack"]["physics"] = "physx5"
            proj = _write_project(
                Path(tmp),
                p_p2,
                {
                    "crates/rhi/src/multi.rs": "pub(crate) use crate::{\n  core,\n  world,\n};\nuse super::audio::Mix;\n",
                    "crates/core/src/zig_imp.zig": 'const w = @import("../world.zig");\n',
                    "crates/editor_abi/bridge.cpp": '#include "runtime_app/main.hpp"\n',
                    "crates/editor_shell/Alias.cs": "using W = Engine.World.Component;\n",
                    "crates/physics/px.cpp": "#include <PxPhysicsAPI.h>\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "crates", "--check-hygiene", "crates", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            # PhysX5 declared -> PxPhysicsAPI.h allowed cleanly (0 legacy physics violations)
            self.assertEqual(receipt["legacy_trap_check"]["status"], "pass")
            # 4 layer violations caught: multi.rs (world, audio), zig_imp.zig (world), Alias.cs (world)
            self.assertEqual(len(receipt["layer_check"]["violations"]), 4, receipt["layer_check"]["violations"])

            proc_to = self._run_verifier([str(proj), "--milestone", "M0", "--run-gates", "--timeout", "0", "--json"])
            self.assertEqual(proc_to.returncode, 1)
            self._parse_receipt(proc_to)

    def test_r3_p1_pascalcase_csharp_abi_isolation_and_p2_hardening(self) -> None:
        from unittest import mock
        import verify_milestone as vm

        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'

        # R3 P1: Idiomatic C# PascalCase EditorShell importing RuntimeApp / RenderFeatures MUST fail!
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t3_aaa_profile(pass_cmd),
                {
                    "src/EditorABI/Bridge.cpp": '#include "RuntimeApp/Entry.hpp"\n',
                    "src/EditorShell/InspectorPanel.cs": "using Engine.RuntimeApp;\nusing Engine.RenderFeatures;\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(len(receipt["layer_check"]["violations"]), 2, receipt["layer_check"]["violations"])

        # R3 P1 sanity: Render2D PascalCase matches 'render2d' without spurious underscore
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t1_2d_profile(pass_cmd),
                {
                    "src/Core/Clock.hpp": "#pragma once\n",
                    "src/Render2D/Batch.cpp": '#include "Core/Clock.hpp"\n',
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)

        # R3 P2 #1, #2, #3: Empty src dir fails; defined(__spirv__) == 0 fails; <io.h> and <assimp/scene.h> pass
        with tempfile.TemporaryDirectory() as tmp:
            p = _t3_aaa_profile(pass_cmd)
            p["modules"].append({"name": "io", "layer": 1, "depends_on": ["core"], "owns_capabilities": [], "hot_path": False})
            p["modules"].append({"name": "scene", "layer": 3, "depends_on": ["core"], "owns_capabilities": [], "hot_path": False})
            proj = _write_project(
                Path(tmp),
                p,
                {
                    "empty_src/.keep": "",
                    "src/core/sys.cpp": "#include <io.h>\n",
                    "src/render_features/mesh.cpp": '#include "core/sys.hpp"\n#include <assimp/scene.h>\n',
                    "shaders/eq_zero.hlsl": "#if defined(__spirv__) == 0\n[[vk::push_constant]] uint g;\n#endif\n",
                },
            )
            proc_empty = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "empty_src", "--check-hygiene", "empty_src", "--json"])
            self.assertEqual(proc_empty.returncode, 1)
            r_emp = self._parse_receipt(proc_empty)
            self.assertEqual(r_emp["layer_check"]["status"], "fail")
            self.assertEqual(r_emp["legacy_trap_check"]["status"], "fail")

            proc_sys = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc_sys.returncode, 0, proc_sys.stdout)

            proc_hlsl = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc_hlsl.returncode, 1)

        # R3 P2 #4, #5: Slang `implementing` skipped cleanly; timeout in compiler returns fail receipt instead of crash
        with tempfile.TemporaryDirectory() as tmp:
            p_s = _t3_aaa_profile(pass_cmd)
            proj = _write_project(
                Path(tmp),
                p_s,
                {"shaders/impl.slang": "implementing shared;\nfloat helper() { return 0.5; }\n"},
            )
            with mock.patch.object(vm.shutil, "which", return_value="/usr/bin/slangc"):
                args = vm.argparse.Namespace(
                    project_root=str(proj), engine_dir=None, milestone="M0",
                    check_layers=None, module_map=None, check_shaders="shaders",
                    compile_shaders=True, require_shader_compilers=True,
                    check_hygiene=None, run_gates=False, timeout=10, json=True,
                )
                receipt = vm.verify_project(args)
                _validate_receipt_schema(receipt, self.receipt_schema)
                self.assertEqual(receipt["verdict"], "pass")

        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                _t3_aaa_profile(pass_cmd),
                {"shaders/v.hlsl": "float4 VSMain() : SV_Position { return float4(0,0,0,1); }\n"},
            )
            with mock.patch.object(vm.shutil, "which", return_value="/usr/bin/dxc"), \
                 mock.patch.object(vm.subprocess, "run", side_effect=subprocess.TimeoutExpired("dxc", 15)):
                args = vm.argparse.Namespace(
                    project_root=str(proj), engine_dir=None, milestone="M0",
                    check_layers=None, module_map=None, check_shaders="shaders",
                    compile_shaders=True, require_shader_compilers=True,
                    check_hygiene=None, run_gates=False, timeout=10, json=True,
                )
                receipt = vm.verify_project(args)
                _validate_receipt_schema(receipt, self.receipt_schema)
                self.assertEqual(receipt["verdict"], "fail")
                self.assertEqual(receipt["shader_check"]["compiler_runs"][0]["status"], "fail")

    def test_r4_live_dxc_slangc_and_p2_rust_csharp_multidir_hardening(self) -> None:
        import shutil
        import verify_milestone as vm

        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'

        # R4 P1 #1 & #2 via live dxc + slangc when present on host (skipped cleanly only if absent in CI)
        if shutil.which("slangc") and shutil.which("dxc"):
            with tempfile.TemporaryDirectory() as tmp:
                p_live = _t3_aaa_profile(pass_cmd)
                p_live["stack"]["graphics_api"] = "vulkan + dx12"
                proj = _write_project(
                    Path(tmp),
                    p_live,
                    {
                        "shaders/shared.slang": "module shared;\npublic float3 shade() { return float3(1.0); }\n",
                        "shaders/vis.slang": 'import shared;\n[shader("fragment")] float4 fragMain() : SV_Target { return float4(shade(), 1.0); }\n',
                        "shaders/mesh_and_comp.hlsl": (
                            'struct PC { uint x; };\n'
                            '#if defined(__spirv__)\n[[vk::push_constant]] PC g_pc;\n#endif\n'
                            'struct MeshOut { float4 pos : SV_Position; };\n'
                            '[outputtopology("triangle")]\n'
                            '[numthreads(1, 1, 1)]\n'
                            'void MSMain(out vertices MeshOut verts[3], out indices uint3 tris[1]) { SetMeshOutputCounts(3, 1); verts[0].pos = float4(0,0,0,1); verts[1].pos = float4(1,0,0,1); verts[2].pos = float4(0,1,0,1); tris[0] = uint3(0,1,2); }\n'
                            '[numthreads(1, 1, 1)]\n'
                            'void CSMain(uint3 dtid : SV_DispatchThreadID) {}\n'
                        ),
                    },
                )
                proc = self._run_verifier([
                    str(proj), "--milestone", "M0", "--check-shaders", "shaders",
                    "--compile-shaders", "--require-shader-compilers", "--json",
                ])
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                receipt = self._parse_receipt(proc)
                self.assertEqual(receipt["verdict"], "pass", receipt)
                tgts = {(r["tool"], r["target"], r["status"]) for r in receipt["shader_check"]["compiler_runs"]}
                self.assertIn(("slangc", "dxil", "pass"), tgts)
                self.assertIn(("slangc", "spirv", "pass"), tgts)
                self.assertIn(("dxc", "dxil_ms_6_6", "pass"), tgts)
                self.assertIn(("dxc", "dxil_cs_6_6", "pass"), tgts)
                self.assertIn(("dxc", "spirv_cs_6_6", "pass"), tgts)

        # R4 P2 #1, #2, #3, #4, #5, #8: Rust ns::{core,world} & ::world & two use on one line;
        # C# third-party Silk.NET.Core does NOT false-trigger while Engine.World catches bypass;
        # multi-dir --check-layers + --check-hygiene; BulletDynamics legacy trap; _split_cmd empty ""
        self.assertEqual(vm._split_cmd('cmd "" --flag=1'), ["cmd", "", "--flag=1"])
        with tempfile.TemporaryDirectory() as tmp:
            p = _t3_aaa_profile(pass_cmd, language="rust")
            p["modules"].append({"name": "input", "layer": 0, "depends_on": [], "owns_capabilities": [], "hot_path": False})
            proj = _write_project(
                Path(tmp),
                p,
                {
                    "src/rhi/multi_stmt.rs": "use core::A; use world::B;\nuse ::audio::Sfx;\nuse engine::{core, physics};\n",
                    "src/physics/b.cpp": "#include <BulletDynamics/Dynamics/btDiscreteDynamicsWorld.h>\n",
                    "editor/editor_shell/Ok.cs": "using Silk.NET.Core;\nusing Avalonia.Input;\nusing Vanguard3D.EditorAbi;\n",
                },
            )
            proc = self._run_verifier([
                str(proj), "--milestone", "M0",
                "--check-layers", "src", "editor",
                "--check-hygiene", "src", "editor",
                "--json",
            ])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            # Only Rust violations (world, audio, physics) — ZERO C# false positives!
            layer_files = [Path(v["file"]).name for v in receipt["layer_check"]["violations"]]
            self.assertTrue(all(f == "multi_stmt.rs" for f in layer_files), receipt["layer_check"]["violations"])
            self.assertEqual(len(receipt["layer_check"]["violations"]), 3)
            self.assertEqual(receipt["legacy_trap_check"]["violations"][0]["pattern"], "legacy_physics_api")

    def test_completeness_physx_throw_rust_alias_and_shader_targets(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
        # bare stack.physics='physx' allows <PxPhysicsAPI.h>, whereas 'jolt' fails;
        # C++ throw in hot_path fails while C# throw and cold-path C++ throw pass;
        # Rust `use world as w;` alias is caught by layer check.
        p = _t3_aaa_profile(pass_cmd, language="c++23")
        p["stack"]["physics"] = "physx"
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p,
                {
                    "src/physics/phys.cpp": "#include <PxPhysicsAPI.h>\n",
                    "src/world/tick.cpp": "void tick() { throw 1; }\n",
                    "src/runtime_app/cold.cpp": "void load() { throw 1; }\n",
                    "editor/editor_shell/Ui.cs": "void Check() { throw new Exception(); }\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-hygiene", "src", "editor", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            self.assertEqual(len(receipt["legacy_trap_check"]["violations"]), 1)
            self.assertEqual(receipt["legacy_trap_check"]["violations"][0]["pattern"], "cpp_exceptions")
            self.assertEqual(Path(receipt["legacy_trap_check"]["violations"][0]["file"]).name, "tick.cpp")

        with tempfile.TemporaryDirectory() as tmp:
            p_rust = _t3_aaa_profile(pass_cmd, language="rust")
            proj_r = _write_project(
                Path(tmp),
                p_rust,
                {"src/rhi/alias.rs": "use world as w;\nuse crate::{core, physics as phys};\n"},
            )
            proc_r = self._run_verifier([str(proj_r), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc_r.returncode, 1)
            receipt_r = self._parse_receipt(proc_r)
            targets = sorted(v["to_module"] for v in receipt_r["layer_check"]["violations"])
            self.assertEqual(targets, ["physics", "world"])

        import verify_milestone as vm
        self.assertIn(("wgsl", ["-target", "wgsl"]), vm._select_shader_targets("wgpu", ".slang"))
        self.assertEqual(vm._select_shader_targets("webgpu", ".slang"), [("wgsl", ["-target", "wgsl"])])
        self.assertEqual(vm._select_shader_targets("metal", ".hlsl"), [("dxil", [])])

    def test_domain_specialist_hardening_and_live_rt_spirv(self) -> None:
        import shutil
        import verify_milestone as vm

        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'

        # 1) Cold-path exemptions, string safety, vendor skip, angled 3rd-party include (<Jolt/Core/Memory.h>),
        # flat files, L6->L6 allowed, and real traps (new Widget, Rust Arc, C# lock, flat world.hpp, C++23 import,
        # Rust crate::world::, C# inline Engine.World., ImGui in L3, C-ABI C++ leak, SDL2/Box2D 2.4)
        with tempfile.TemporaryDirectory() as tmp:
            p = _t3_aaa_profile(pass_cmd)
            p["modules"].append({"name": "editor_ui", "layer": 6, "depends_on": ["editor_shell"], "owns_capabilities": [], "hot_path": False})
            proj = _write_project(
                Path(tmp),
                p,
                {
                    "src/core/core_init.cpp": "int* p = new int(1);\n",
                    "src/core/arena.cpp": (
                        "const char* msg = \"std::shared_ptr malloc new Foo\";\n"
                        "void* cold = malloc(64); // cold-path\n"
                        "// cold-path-begin\nvoid grow() { throw 1; }\n// cold-path-end\n"
                        "void* in_place = new (cold) int(5);\n"
                    ),
                    "src/core/third_party/stb.cpp": "void* p = malloc(8);\n",
                    "src/physics/jolt_ok.cpp": "#include <Jolt/Core/Memory.h>\n",
                    "src/physics/bad_hot.cpp": "auto x = new Collider();\nstd::unordered_map<int,int> m;\n",
                    "src/render_features/flat_leak.cpp": '#include "world.hpp"\nimport world;\n',
                    "src/editor_abi/abi.h": "#pragma once\n#ifdef __cplusplus\nextern \"C\" {\n#endif\ntypedef struct { unsigned size; } AbiInfo;\n#ifdef __cplusplus\n}\n#endif\n",
                    "src/editor_abi/bad_abi.hpp": "#include <string>\nclass Leak {};\n",
                    "src/editor_shell/Shell.cs": "namespace S {}\n",
                    "src/editor_ui/Panel.cs": "using Engine.EditorShell;\n",
                    "src/world/cs_inline.cs": "using System;\nclass C { void F() { var e = Vanguard3D.RenderFeatures.Pass.Create(); } }\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc.returncode, 1)
            receipt = self._parse_receipt(proc)
            # Layer violations: flat_leak.cpp ("world.hpp" + import world), cs_inline.cs upward FQN, plus detected cycle!
            layer_viol_reasons = " | ".join(v["reason"] for v in receipt["layer_check"]["violations"])
            self.assertEqual(len(receipt["layer_check"]["violations"]), 4, receipt["layer_check"]["violations"])
            self.assertIn("world", layer_viol_reasons)
            self.assertIn("cycle detected", layer_viol_reasons)
            # Hygiene violations: bad_abi.hpp (#include <string> + class Leak) + bad_hot.cpp (raw_new + unordered_map)
            hyg_pats = sorted(v["pattern"] for v in receipt["legacy_trap_check"]["violations"])
            self.assertEqual(hyg_pats, ["c_abi_leak", "c_abi_leak", "raw_new", "std::unordered_map"], receipt["legacy_trap_check"]["violations"])

        # 2) Embedded debug UI ImGui ban in L0..3 + flat Zig/Rust files + SDL2/Box2D 2.4 + Rust/C# hot traps
        with tempfile.TemporaryDirectory() as tmp:
            p2d = _t1_2d_profile(pass_cmd)
            p2d["capabilities"]["editor"] = "embedded_debug_ui"
            p2d["stack"]["language"] = "rust"
            proj2 = _write_project(
                Path(tmp),
                p2d,
                {
                    "src/core.zig": "pub const ok = 1;\n",
                    "src/render2d.rs": "fn draw() { let a = Arc::new(1); crate::world::spawn(); }\n",
                    "src/world/bad.cpp": "#include <imgui.h>\n#include <SDL2/SDL.h>\n#include <box2d/b2_world.h>\n",
                    "src/physics/p.cs": "void Step() { lock (obj) {} }\n",
                },
            )
            proc2 = self._run_verifier([str(proj2), "--milestone", "M0", "--check-layers", "src", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc2.returncode, 1)
            r2 = self._parse_receipt(proc2)
            l2_reasons = " | ".join(v["reason"] for v in r2["layer_check"]["violations"])
            self.assertIn("ImGui", l2_reasons)
            self.assertIn("world", l2_reasons)
            h2_pats = sorted(v["pattern"] for v in r2["legacy_trap_check"]["violations"])
            self.assertEqual(h2_pats, ["csharp_lock", "legacy_physics_api", "legacy_sdl2", "rust_arc_box"])

        # 3) Stage-suffixed quad.vs.hlsl + .slangh + sdl_gpu platform-aware targets + live dxc SPIR-V lib_6_6 RT + slangc -warnings-as-errors
        sdl_tgts = vm._select_shader_targets("sdl_gpu", ".slang", ["windows", "macos"])
        self.assertEqual([t[0] for t in sdl_tgts], ["spirv", "dxil", "metal"])
        dxc_spirv_flags = dict(vm._select_shader_targets("vulkan", ".hlsl", ["windows", "linux"]))["spirv"]
        self.assertIn("-fvk-use-scalar-layout", dxc_spirv_flags)

        if shutil.which("dxc") and shutil.which("slangc"):
            with tempfile.TemporaryDirectory() as tmp:
                p_rt = _t3_aaa_profile(pass_cmd)
                p_rt["stack"]["graphics_api"] = "vulkan + dx12"
                p_rt["capabilities"]["rtgi"] = "hardware"
                proj_rt = _write_project(
                    Path(tmp),
                    p_rt,
                    {
                        "shaders/defs.slangh": "#pragma once\n",
                        "shaders/quad.vs.hlsl": "#ifdef USE_TEST\nfloat4 main() : SV_Position { return float4(0,0,0,1); }\n#endif\n",
                        "shaders/rt.hlsl": '[shader("raygeneration")] void RayGen() {}\n',
                        "shaders/pass.slang": '[shader("fragment")] float4 fs() : SV_Target { return float4(1,0,0,1); }\n',
                    },
                )
                proc_rt = self._run_verifier([
                    str(proj_rt), "--milestone", "M0", "--check-shaders", "shaders",
                    "--compile-shaders", "--shader-define", "USE_TEST=1",
                    "--require-shader-compilers", "--json",
                ])
                self.assertEqual(proc_rt.returncode, 0, proc_rt.stdout + proc_rt.stderr)
                r_rt = self._parse_receipt(proc_rt)
                self.assertEqual(r_rt["verdict"], "pass", r_rt)
                runs = {(r["tool"], r["target"], r["status"]) for r in r_rt["shader_check"]["compiler_runs"]}
                self.assertIn(("dxc", "spirv_lib_6_6", "pass"), runs)
                self.assertIn(("dxc", "dxil_lib_6_6", "pass"), runs)
                self.assertIn(("dxc", "spirv_vs_6_6", "pass"), runs)
                self.assertIn(("slangc", "spirv", "pass"), runs)

        # 4) Sweep fixes: ASMain/DispatchMesh (no cs_6_6 misclass), :: ret type, skip vendor shaders, sdl_gpu push_constant ban,
        # Rust core::ffi::c_void ok + unclosed `if crate::world::...` caught + workspace `world::Entity::spawn()`,
        # C# verbatim @"..." & C++14 1'000 digit sep don't blind traps, // cold-path string doesn't skip lines,
        # Zig allocator + L1..3 fiber_dag thread_local + C-ABI refs/std headers, relative gate cwd resolution.
        with tempfile.TemporaryDirectory() as tmp:
            p_sw = _t3_aaa_profile(pass_cmd)
            p_sw["modules"].insert(7, {"name": "editor_app", "layer": 4, "depends_on": ["core", "world"], "owns_capabilities": [], "hot_path": False})
            p_sw["capabilities"]["editor"] = "embedded_debug_ui"
            proj_sw = _write_project(
                Path(tmp),
                p_sw,
                {
                    "src/core/init.cpp": "auto* x = new int(1);\n",
                    "src/core/str_cold.cpp": 'const char* fake = "// cold-path-begin";\nint sep = 1\'000;\nstd::map<int,int> bad;\n',
                    "src/core/good.zig": "pub const ok = 1;\n",
                    "src/physics/bad.zig": "const gpa = std.heap.GeneralPurposeAllocator(.{}){};\n",
                    "src/rhi/tls.cpp": "thread_local int g_slot = 0;\n",
                    "src/rhi/fn.rs": (
                        "use core::ffi::c_void;\n"
                        'const S: &str = "crate::world::fake";\n'
                        "fn f() {\n"
                        "  if crate::world::ok() {\n"
                        "    world::Entity::spawn();\n"
                        "  }\n"
                        "}\n"
                    ),
                    "src/runtime_app/ui.cpp": "#include <imgui.h>\n",
                    "src/editor_abi/bad_ref.h": "#include <vector>\nvoid f(const Item &x) noexcept;\n",
                    "src/physics/Ok.cs": '@"C:\\dir\\"\n',
                    "src/physics/Bad.cs": '@"C:\\dir\\"\nclass B { void M() { lock (o) {} } }\n',
                    "shaders/vendor/ffx_skip.hlsl": "[[vk::push_constant]] uint skip_me;\n",
                    "shaders/amp.hlsl": (
                        "struct Payload { uint a; };\n"
                        "groupshared Payload s_pay;\n"
                        "[numthreads(32, 1, 1)]\n"
                        "void ASMain(uint gtid : SV_GroupThreadID) { DispatchMesh(1, 1, 1, s_pay); }\n"
                    ),
                    "shaders/ns_ret.slang": 'struct NS { struct Out { float4 p : SV_Position; }; };\n[shader("vertex")] NS::Out vs() { NS::Out o; o.p = float4(0,0,0,1); return o; }\n',
                },
            )
            # Adjust L5 C-ABI check separately (above profile had embedded_debug_ui for runtime_app ImGui check)
            proc_sw = self._run_verifier([
                str(proj_sw), "--milestone", "M0",
                "--check-layers", "src", "--check-hygiene", "src", "--check-shaders", "shaders", "--json",
            ])
            self.assertEqual(proc_sw.returncode, 1)
            r_sw = self._parse_receipt(proc_sw)
            # Layers: ui.cpp (runtime_app ImGui ban) + fn.rs (2 world hits, zero false positives from core::ffi or string!)
            self.assertEqual(len(r_sw["layer_check"]["violations"]), 3, r_sw["layer_check"]["violations"])
            # Hygiene: str_cold.cpp (std::map_set), bad.zig (zig_heap_alloc), tls.cpp (fiber_tls), Bad.cs (csharp_lock)
            h_pats = sorted(v["pattern"] for v in r_sw["legacy_trap_check"]["violations"])
            self.assertEqual(h_pats, ["csharp_lock", "fiber_tls", "std::map_set", "zig_heap_alloc"], r_sw["legacy_trap_check"]["violations"])
            # Shader check without compile: vendor skipped cleanly!
            self.assertEqual(r_sw["shader_check"]["status"], "pass", r_sw["shader_check"])

            # Verify c_abi_external catches bad_ref.h (<vector> + const Item &x + noexcept)
            p_abi = copy.deepcopy(p_sw)
            p_abi["capabilities"]["editor"] = "c_abi_external"
            (proj_sw / ".engine" / "profile.json").write_text(json.dumps(p_abi, indent=2), encoding="utf-8")
            proc_abi = self._run_verifier([str(proj_sw), "--milestone", "M0", "--check-hygiene", "src/editor_abi", "--json"])
            self.assertEqual(proc_abi.returncode, 1)
            r_abi = self._parse_receipt(proc_abi)
            self.assertEqual(len(r_abi["legacy_trap_check"]["violations"]), 2, r_abi["legacy_trap_check"]["violations"])

            # Verify sdl_gpu bans [[vk::push_constant]] + DXIL sm_6_0 on T1 slangc
            p_sdl = _t1_2d_profile(pass_cmd)
            p_sdl["stack"]["graphics_api"] = "sdl_gpu"
            p_sdl["stack"]["shader_language"] = "hlsl"
            p_sdl["capabilities"]["rendering_pipeline"] = "2d_lit"
            proj_sdl = _write_project(Path(tmp) / "sdl", p_sdl, {"shaders/p.hlsl": "[[vk::push_constant]] uint g;\nfloat4 VSMain():SV_Position{return 0;}\n"})
            proc_sdl = self._run_verifier([str(proj_sdl), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc_sdl.returncode, 1)
            self.assertIn("push_constant", proc_sdl.stdout)
            self.assertIn("sm_6_0", dict(vm._select_shader_targets("sdl_gpu", ".slang", ["windows"], "T1_modern_2d"))["dxil"])

            # Verify ASMain detection + live compile if dxc/slangc installed
            entries = vm._detect_hlsl_entries(
                "groupshared uint s;\n[numthreads(32,1,1)] void ASMain() { DispatchMesh(1,1,1,s); }\n"
            )
            self.assertEqual(entries, [("as_6_6", "ASMain")])
            if shutil.which("dxc") and shutil.which("slangc"):
                p_live2 = _t3_aaa_profile(pass_cmd)
                p_live2["stack"]["graphics_api"] = "vulkan + dx12"
                (proj_sw / ".engine" / "profile.json").write_text(json.dumps(p_live2, indent=2), encoding="utf-8")
                proc_l2 = self._run_verifier([
                    str(proj_sw), "--milestone", "M0", "--check-shaders", "shaders",
                    "--compile-shaders", "--require-shader-compilers", "--json",
                ])
                self.assertEqual(proc_l2.returncode, 0, proc_l2.stdout + proc_l2.stderr)
                r_l2 = self._parse_receipt(proc_l2)
                runs2 = {(r["tool"], r["target"], r["status"]) for r in r_l2["shader_check"]["compiler_runs"]}
                self.assertIn(("dxc", "dxil_as_6_6", "pass"), runs2)
                self.assertIn(("dxc", "spirv_as_6_6", "pass"), runs2)
                self.assertIn(("slangc", "spirv", "pass"), runs2)

    def test_r4_csharp_obj_skip_slang_sdl_gpu_workgraphs_rust_std_and_abi(self) -> None:
        import shutil
        import verify_milestone as vm

        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'

        # 1) C# dotnet obj/ & bin/ generated files skipped cleanly
        with tempfile.TemporaryDirectory() as tmp:
            p_cs = _t1_2d_profile(pass_cmd)
            p_cs["stack"]["language"] = "c#"
            p_cs["stack"]["build_system"] = "msbuild"
            p_cs["adrs"] = [{"id": "ADR-0001", "file": "adrs/0001-cs.md", "status": "accepted", "topic": "stack"}]
            proj_cs = _write_project(
                Path(tmp),
                p_cs,
                {
                    ".engine/adrs/0001-cs.md": "# ADR\n## Exit Ramp\nSwap to C++.\n",
                    "src/sim/Sim.cs": "public struct Sim { public int Tick; }\n",
                    "src/sim/obj/Debug/net11.0/Sim.GlobalUsings.g.cs": "global using System.Linq;\n",
                    "src/sim/bin/Debug/net11.0/Generated.cs": "using Engine.World;\n",
                },
            )
            p_cs["modules"] = [
                {"name": "core", "layer": 0, "depends_on": [], "owns_capabilities": ["threading", "determinism"], "hot_path": True},
                {"name": "sim", "layer": 3, "depends_on": ["core"], "owns_capabilities": ["dimension", "rendering_pipeline", "physics", "world_scale", "audio", "editor"], "hot_path": True},
            ]
            (proj_cs / ".engine" / "profile.json").write_text(json.dumps(p_cs, indent=2), encoding="utf-8")
            proc_cs = self._run_verifier([str(proj_cs), "--milestone", "M0", "--check-layers", "src", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc_cs.returncode, 0, proc_cs.stdout + proc_cs.stderr)
            self.assertEqual(self._parse_receipt(proc_cs)["legacy_trap_check"]["files_scanned"], 1)

        # 2) .slang push_constant banned under sdl_gpu + T2 sdl_gpu uses sm_6_0/vulkan1.0 + stray shaders under 'none' fail
        with tempfile.TemporaryDirectory() as tmp:
            p_sg = _t1_2d_profile(pass_cmd)
            p_sg["stack"]["graphics_api"] = "sdl_gpu"
            p_sg["stack"]["shader_language"] = "slang"
            p_sg["capabilities"]["rendering_pipeline"] = "2d_lit"
            proj_sg = _write_project(
                Path(tmp) / "sg",
                p_sg,
                {"shaders/bad.slang": '[[vk::push_constant]] ConstantBuffer<uint> pc;\n[shader("vertex")] float4 vs() : SV_Position { return float4(0,0,0,1); }\n'},
            )
            proc_sg = self._run_verifier([str(proj_sg), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc_sg.returncode, 1)
            self.assertIn("push_constant", proc_sg.stdout)
            self.assertIn("sm_6_0", dict(vm._select_shader_targets("sdl_gpu", ".slang", ["windows"], "T2_modern_3d_aa"))["dxil"])
            self.assertIn("-fspv-target-env=vulkan1.0", dict(vm._select_shader_targets("sdl_gpu", ".hlsl", ["windows"], "T2_modern_3d_aa"))["spirv"])
            self.assertIn("dxil", dict(vm._select_shader_targets("DirectX 12", ".hlsl", ["windows"])))

            p_none = _t1_2d_profile(pass_cmd)
            proj_none = _write_project(Path(tmp) / "none", p_none, {"shaders/stray.hlsl": "float4 VSMain():SV_Position{return 0;}\n"})
            proc_none = self._run_verifier([str(proj_none), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc_none.returncode, 1)
            self.assertIn("shader_language = 'none'", proc_none.stdout)

        # 3) opengl4.6 / box2d 2.4 ADR parity + unrelated 'stack' ADR rejection
        with tempfile.TemporaryDirectory() as tmp:
            p_leg = _t1_2d_profile(pass_cmd)
            p_leg["stack"]["graphics_api"] = "opengl4.6"
            p_leg["stack"]["physics"] = "box2d 2.4"
            p_leg["adrs"] = [{"id": "ADR-0001", "file": "adrs/0001-rust.md", "status": "accepted", "topic": "stack"}]
            proj_leg = _write_project(
                Path(tmp),
                p_leg,
                {
                    ".engine/adrs/0001-rust.md": "# ADR\n## Exit Ramp\nRust stack.\n",
                    "src/render2d/gl.cpp": "#include <GL/glew.h>\n",
                    "src/physics/b2.cpp": "#include <box2d/b2_world.h>\n",
                },
            )
            proc_bad_adr = self._run_verifier([str(proj_leg), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc_bad_adr.returncode, 1)
            self.assertEqual(len(self._parse_receipt(proc_bad_adr)["legacy_trap_check"]["violations"]), 2)
            (proj_leg / ".engine" / "adrs" / "0001-rust.md").write_text(
                "# ADR\nJustifies opengl4.6 and box2d 2.4.\n## Exit Ramp\nMigrate to SDL_GPU + Box2D v3.\n",
                encoding="utf-8",
            )
            proc_good_adr = self._run_verifier([str(proj_leg), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc_good_adr.returncode, 0, proc_good_adr.stdout)

        # 4) Layer-4 ImGui ban (game_app, runtime_server, c_abi_external, subpath), Rust std/nested/raw strings,
        # C++ R"(...)" + import engine.world, CoreInit.cpp cold stem, _Thread_local on non-hot L2, spaced C-ABI ref vs flags&MASK
        with tempfile.TemporaryDirectory() as tmp:
            p_all = _t3_aaa_profile(pass_cmd)
            p_all["modules"].extend([
                {"name": "io", "layer": 1, "depends_on": ["core"], "owns_capabilities": [], "hot_path": False},
                {"name": "net", "layer": 2, "depends_on": ["core", "io"], "owns_capabilities": [], "hot_path": False},
                {"name": "game_app", "layer": 4, "depends_on": ["core", "world"], "owns_capabilities": [], "hot_path": False},
                {"name": "runtime_server", "layer": 4, "depends_on": ["core", "world"], "owns_capabilities": [], "hot_path": False},
                {"name": "editor_app", "layer": 4, "depends_on": ["core", "world"], "owns_capabilities": [], "hot_path": False},
            ])
            p_all["capabilities"]["editor"] = "embedded_debug_ui"
            proj_all = _write_project(
                Path(tmp),
                p_all,
                {
                    "src/core/CoreInit.cpp": "auto* x = new int(1);\n",
                    "src/physics/cold_tls.cpp": "_Thread_local int g_tls = 0;\n",
                    "src/audio/non_hot_tls.cpp": "__thread int g_aud_tls = 0;\n",
                    "src/physics/ok_raw.cpp": 'const char* sh = R"glsl(\n#include "world/leak.hpp"\nstd::mutex m;\n)glsl";\n',
                    "src/rhi/dot_mod.cpp": "import engine.world;\n",
                    "src/rhi/net_ok.rs": 'use std::{io, net::UdpSocket};\nuse alloc::vec::Vec;\nconst S: &str = r#"use world::Fake;"#;\nfn r() { let _ = std::io::empty(); }\n',
                    "src/rhi/bad_rs.rs": "use engine::world::Entity;\nuse engine::{sub::{physics::Body}};\nfn f() { engine::audio::Play(); }\n",
                    "src/rhi/lock.rs": "fn step(m: &Mutex<i32>, rw: &RwLock<i32>) { let _ = m.lock(); let _ = rw.read(); }\n",
                    "src/game_app/g.cpp": '#include "vendor/imgui/imgui.h"\n',
                    "src/runtime_server/s.cpp": "#include <imgui.h>\n",
                    "src/editor_app/e.cpp": "#include <imgui.h>\n",
                    "src/editor_abi/good_and_bad.h": "#define HAS(f) (f&MASK)\nstatic inline int m(int f) { return f&MASK; }\nvoid g(Item &y);\nvoid mv(Item &&z);\n",
                },
            )
            proc_all = self._run_verifier([str(proj_all), "--milestone", "M0", "--check-layers", "src", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc_all.returncode, 1)
            r_all = self._parse_receipt(proc_all)
            l_reasons = [v["reason"] for v in r_all["layer_check"]["violations"]]
            self.assertEqual(len(l_reasons), 6, r_all["layer_check"]["violations"])
            h_pats = sorted(v["pattern"] for v in r_all["legacy_trap_check"]["violations"])
            self.assertEqual(h_pats, ["fiber_tls", "fiber_tls", "rust_mutex", "rust_mutex"], r_all["legacy_trap_check"]["violations"])

            p_cabi = copy.deepcopy(p_all)
            p_cabi["capabilities"]["editor"] = "c_abi_external"
            (proj_all / ".engine" / "profile.json").write_text(json.dumps(p_cabi, indent=2), encoding="utf-8")
            proc_abi = self._run_verifier([str(proj_all), "--milestone", "M0", "--check-layers", "src/editor_app", "--check-hygiene", "src/editor_abi", "--json"])
            self.assertEqual(proc_abi.returncode, 1)
            r_cabi = self._parse_receipt(proc_abi)
            self.assertEqual(len(r_cabi["layer_check"]["violations"]), 1)
            self.assertEqual(len(r_cabi["legacy_trap_check"]["violations"]), 2, r_cabi["legacy_trap_check"]["violations"])

        # 5) HLSL Work Graphs [Shader("node")] -> lib_6_8 (DXIL only) & multi-entry DXR lib_6_6 dedup
        wg_src = '[Shader("node")]\n[NodeLaunch("broadcasting")]\n[NodeDispatchGrid(1,1,1)]\n[numthreads(32,1,1)]\nvoid NodeMain() {}\n'
        self.assertEqual(vm._detect_hlsl_entries(wg_src), [("lib_6_8", "NodeMain")])
        dxr_src = (
            "struct Payload { float c; };\n"
            '[shader("raygeneration")] void RG(){}\n'
            '[shader("closesthit")] void CH(inout Payload p, in BuiltInTriangleIntersectionAttributes a){ p.c = a.barycentrics.x; }\n'
        )
        self.assertEqual(vm._detect_hlsl_entries(dxr_src), [("lib_6_6", "RG"), ("lib_6_6", "CH")])
        if shutil.which("dxc"):
            with tempfile.TemporaryDirectory() as tmp:
                p_wg = _t3_aaa_profile(pass_cmd)
                p_wg["stack"]["graphics_api"] = "vulkan + DirectX 12"
                proj_wg = _write_project(
                    Path(tmp),
                    p_wg,
                    {"shaders/node.hlsl": wg_src, "shaders/rt.hlsl": dxr_src},
                )
                proc_wg = self._run_verifier([str(proj_wg), "--milestone", "M0", "--check-shaders", "shaders", "--compile-shaders", "--require-shader-compilers", "--json"])
                self.assertEqual(proc_wg.returncode, 0, proc_wg.stdout + proc_wg.stderr)
                runs = self._parse_receipt(proc_wg)["shader_check"]["compiler_runs"]
                node_runs = [(r["target"], r["status"]) for r in runs if r["file"] == "node.hlsl"]
                rt_runs = [(r["target"], r["status"]) for r in runs if r["file"] == "rt.hlsl"]
                self.assertEqual(node_runs, [("dxil_lib_6_8", "pass")])
                self.assertEqual(sorted(rt_runs), [("dxil_lib_6_6", "pass"), ("spirv_lib_6_6", "pass")])

    def test_r5_sdl_gpu_slang_dxil_rust_cabi_and_rel_gates(self) -> None:
        import shutil
        import verify_milestone as vm

        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'

        # 1) SDL_GPU Slang DXIL : register(..., spaceN) pass + missing register / wrong space / VS-FS UAV / __spirv__ in Slang / multi-entry target labels / Work Graphs rejections
        with tempfile.TemporaryDirectory() as tmp:
            p_sg = _t1_2d_profile(pass_cmd)
            p_sg["stack"]["graphics_api"] = "sdl-gpu"
            p_sg["stack"]["shader_language"] = "slang"
            p_sg["capabilities"]["rendering_pipeline"] = "2d_lit"
            valid_slang = (
                "struct UBO { float4 tint; };\n"
                "[[vk::binding(0, 2)]] Sampler2D g_tex : register(t0, space2) : register(s0, space2);\n"
                "[[vk::binding(0, 3)]] ConstantBuffer<UBO> g_ubo : register(b0, space3);\n"
                '[shader("fragment")] float4 fs(float2 uv : TEXCOORD0) : SV_Target { return g_tex.Sample(uv) * g_ubo.tint; }\n'
            )
            proj_ok = _write_project(Path(tmp) / "sg_ok", p_sg, {"shaders/sprite.slang": valid_slang})
            flags = ["--compile-shaders", "--require-shader-compilers"] if shutil.which("slangc") else []
            proc_ok = self._run_verifier([str(proj_ok), "--milestone", "M0", "--check-shaders", "shaders", *flags, "--json"])
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stdout + proc_ok.stderr)

            bad_shaders = {
                "shaders/missing_reg.slang": '[[vk::binding(0, 2)]] Sampler2D t;\n[shader("fragment")] float4 fs():SV_Target{return 0;}\n',
                "shaders/spirv_guard.slang": '#if defined(__spirv__)\n[[vk::binding(0, 2)]] Sampler2D t : register(t0, space2) : register(s0, space2);\n#endif\n[shader("fragment")] float4 fs():SV_Target{return 0;}\n',
                "shaders/uav_fs.hlsl": "RWStructuredBuffer<uint> out_buf : register(u0, space2);\nfloat4 FSMain():SV_Target{return 0;}\n",
                "shaders/bad_fs_sp.hlsl": "ConstantBuffer<uint4> u : register(b0, space0);\nfloat4 PSMain():SV_Target{return 0;}\n",
                "shaders/node.slang": '[shader("node")] void N(){}\n',
            }
            for srel, scont in bad_shaders.items():
                with self.subTest(bad_shader=srel):
                    proj_b = _write_project(Path(tmp) / Path(srel).stem, p_sg, {srel: scont})
                    pb = self._run_verifier([str(proj_b), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
                    self.assertEqual(pb.returncode, 1, f"{srel} must fail sdl_gpu check")

            self.assertEqual(vm._detect_hlsl_entries("float4 FSMain():SV_Target{return 0;}\n"), [("ps_6_6", "FSMain")])

            # Vulkan-only lib_6_8 fails cleanly; header-only dir fails --require-shader-compilers
            p_vk = _t3_aaa_profile(pass_cmd)
            proj_vk_wg = _write_project(Path(tmp) / "vk_wg", p_vk, {"shaders/wg.hlsl": '[Shader("node")][NodeLaunch("broadcasting")][numthreads(32,1,1)] void N(){}\n'})
            p_vwg = self._run_verifier([str(proj_vk_wg), "--milestone", "M0", "--check-shaders", "shaders", "--compile-shaders", "--json"])
            self.assertEqual(p_vwg.returncode, 1)
            self.assertIn("lib_6_8", p_vwg.stdout)

            proj_hdr = _write_project(Path(tmp) / "hdr_only", p_sg, {"shaders/common.slangh": "#pragma once\n"})
            p_hdr = self._run_verifier([str(proj_hdr), "--milestone", "M0", "--check-shaders", "shaders", "--compile-shaders", "--require-shader-compilers", "--json"])
            self.assertEqual(p_hdr.returncode, 1)

            if shutil.which("slangc"):
                multi_slang = (
                    '[shader("vertex")] float4 vs() : SV_Position { return float4(0,0,0,1); }\n'
                    '[shader("fragment")] float4 fs() : SV_Target { return float4(1,0,0,1); }\n'
                )
                p_vk2 = _t3_aaa_profile(pass_cmd)
                proj_ms = _write_project(Path(tmp) / "ms", p_vk2, {"shaders/both.slang": multi_slang})
                p_ms = self._run_verifier([str(proj_ms), "--milestone", "M0", "--check-shaders", "shaders", "--compile-shaders", "--require-shader-compilers", "--json"])
                self.assertEqual(p_ms.returncode, 0, p_ms.stdout + p_ms.stderr)
                tgts = {r["target"] for r in self._parse_receipt(p_ms)["shader_check"]["compiler_runs"]}
                self.assertEqual(tgts, {"spirv:vs", "spirv:fs"})

        # 2) Strict ADR parity: non-legacy rendering ADR / comment / Alternatives / missing ADR file MUST NOT bypass legacy checks
        with tempfile.TemporaryDirectory() as tmp:
            p_nl = _t1_2d_profile(pass_cmd)
            p_nl["stack"]["graphics_api"] = "opengl"
            p_nl["adrs"] = [
                {"id": "ADR-0001", "file": "adrs/0001-rad.md", "status": "accepted", "topic": "rendering"},
                {"id": "ADR-0002", "file": "adrs/0002-opengl-missing.md", "status": "accepted", "topic": "stack"},
            ]
            proj_nl = _write_project(
                Path(tmp),
                p_nl,
                {
                    ".engine/adrs/0001-rad.md": "# 2.5D Radiance Cascades\n<!-- opengl -->\n## Alternatives Considered\n- OpenGL: Rejected\n## Exit Ramp\nSwap.\n",
                    "src/render2d/gl.cpp": "#include <GL/glew.h>\n",
                },
            )
            proc_nl = self._run_verifier([str(proj_nl), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc_nl.returncode, 1)

        # 3) C# @$"..." / """...""" / global:: / studio ns, C++ <vanguard3d/world/e.hpp>, Rust external brace / #[cfg] / cold RwLock / thread_local!,
        # Zig smp_allocator, L5 C11 enum/_Static_assert/if(a&&b) safe vs East-const / struct ref / nullptr caught, relative .bat gate without suffix
        with tempfile.TemporaryDirectory() as tmp:
            p_mix = _t3_aaa_profile(pass_cmd)
            p_mix["modules"].append({"name": "game_ok", "layer": 4, "depends_on": ["core", "world"], "owns_capabilities": [], "hot_path": False})
            proj_mix = _write_project(
                Path(tmp),
                p_mix,
                {
                    "src/physics/cs_ok.cs": 'class P { string s = @$"C:\\dir\\"; string r = """\nusing Engine.World;\n"""; }\n',
                    "src/physics/cs_bad.cs": "using global::Vanguard3D.World;\nusing Studio.Vanguard3D.RenderFeatures;\n",
                    "src/rhi/angled_leak.cpp": "#include <vanguard3d/world/e.hpp>\n",
                    "src/rhi/rust_ok.rs": "use bevy_ecs::{world::World, query::Query};\nfn init() { let _ = RwLock::new(1); } // cold-path\nfn step(io_buf: &Reader) { let _ = io_buf.read(); }\n",
                    "src/rhi/rust_bad.rs": "#[cfg(test)] use crate::{core, world};\nuse crate::rhi::{self, super::audio::Mix};\nthread_local! { static X: u32 = 0; }\n",
                    "src/physics/zig_smp.zig": "const a = std.heap.smp_allocator;\n",
                    "src/editor_abi/abi_ok_bad.h": (
                        "enum { M = (FLAG_A & FLAG_B) };\n"
                        "_Static_assert((F & M) == 0, \"ok\");\n"
                        "static inline int h(int a, int b) {\n"
                        "  if (a && b) {\n"
                        "    return (a & b);\n"
                        "  }\n"
                        "  return 0;\n"
                        "}\n"
                        "void east(Item const &x);\n"
                        "struct Bad { int& r; };\n"
                        "void *p = nullptr;\n"
                    ),
                },
            )
            proc_mix = self._run_verifier([str(proj_mix), "--milestone", "M0", "--check-layers", "src", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc_mix.returncode, 1)
            rm = self._parse_receipt(proc_mix)
            l_files = sorted(Path(v["file"]).name for v in rm["layer_check"]["violations"])
            self.assertEqual(l_files, ["angled_leak.cpp", "cs_bad.cs", "cs_bad.cs", "rust_bad.rs", "rust_bad.rs"], rm["layer_check"]["violations"])
            h_pats = sorted(v["pattern"] for v in rm["legacy_trap_check"]["violations"])
            self.assertEqual(h_pats, ["c_abi_leak", "c_abi_leak", "c_abi_leak", "fiber_tls", "zig_heap_alloc"], rm["legacy_trap_check"]["violations"])

            # Relative gate resolution without extension on Windows
            if os.name == "nt":
                (proj_mix / "build").mkdir()
                (proj_mix / "build" / "smoke.bat").write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
                p_mix["milestones"][0]["headless_gates"] = ["build/smoke --headless"]
                (proj_mix / ".engine" / "profile.json").write_text(json.dumps(p_mix, indent=2), encoding="utf-8")
                proc_rel = self._run_verifier([str(proj_mix), "--milestone", "M0", "--run-gates", "--json"])
                self.assertEqual(proc_rel.returncode, 0, proc_rel.stdout + proc_rel.stderr)

    def test_r6_sdl_gpu_slang_cabi_module_map_zig_and_win_gates(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'

        # 1. "baremetal" platform must NOT match "metal"; SDL_GPU FS RWTexture2D, combined VS+FS space4,
        # DXIL Sampler2D missing s-register, SPIR-V missing vk::binding, out-of-order StructuredBuffer before Sampler2D,
        # and .hlsl Work Graph under sdl_gpu & Vulkan-only without --compile-shaders
        p_sdl = _t1_2d_profile(pass_cmd)
        p_sdl["stack"]["graphics_api"] = "sdl_gpu (baremetal)"
        p_sdl["stack"]["shader_language"] = "slang"
        p_sdl["target_platforms"] = ["windows", "linux"]
        bad_slang = (
            '[[vk::binding(0, 2)]] RWTexture2D<float4> rwTex : register(u0, space2);\n'
            '[[vk::binding(1, 2)]] StructuredBuffer<float4> buf : register(t0, space2);\n'
            'Sampler2D albedo : register(t1, space2);\n'
            'Sampler2D detail : register(t2, space2) : register(s0, space2);\n'
            '[shader("fragment")] float4 fs_main() : SV_Target { return float4(1, 1, 1, 1); }\n'
        )
        bad_combo = (
            '[[vk::binding(0, 4)]] Sampler2D badTex : register(t0, space4) : register(s0, space4);\n'
            '[shader("vertex")] float4 vs_main() : SV_Position { return float4(0, 0, 0, 1); }\n'
            '[shader("fragment")] float4 fs_main() : SV_Target { return float4(1, 1, 1, 1); }\n'
        )
        hlsl_wg = '[Shader("node")] [NodeLaunch("broadcasting")] void wg_main() {}\n'
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_sdl,
                {
                    "shaders/bad.slang": bad_slang,
                    "shaders/combo.slang": bad_combo,
                    "shaders/wg.hlsl": hlsl_wg,
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc.returncode, 1)
            r = self._parse_receipt(proc)
            reasons = "\n".join(v["reason"] for v in r["shader_check"]["hygiene_violations"])
            self.assertIn("UAV", reasons)
            self.assertIn("register(sN, spaceX)", reasons)
            self.assertIn("vk::binding", reasons)
            self.assertIn("sampler -> texture -> buffer", reasons)
            self.assertIn("space4", reasons)
            self.assertIn("Work Graph", reasons)

        # Clean sdl_gpu shader on "baremetal" compiles without targeting metallib/metal
        with tempfile.TemporaryDirectory() as tmp:
            proj_ok = _write_project(
                Path(tmp),
                p_sdl,
                {
                    "shaders/ok.slang": (
                        '[[vk::binding(0, 2)]] Sampler2D tex : register(t0, space2) : register(s0, space2);\n'
                        '[shader("fragment")] float4 fs_main() : SV_Target { return tex.Sample(float2(0, 0)); }\n'
                    ),
                },
            )
            proc_ok = self._run_verifier([
                str(proj_ok), "--milestone", "M0", "--check-shaders", "shaders", "--compile-shaders", "--json",
            ])
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stdout + proc_ok.stderr)
            r_ok = self._parse_receipt(proc_ok)
            compiled_targets = {run["target"] for run in r_ok["shader_check"]["compiler_runs"]}
            self.assertNotIn("metal", compiled_targets)

        # Vulkan-only .hlsl Work Graph rejected without --compile-shaders
        p_vk = _t3_aaa_profile(pass_cmd, language="c++23")
        p_vk["stack"]["graphics_api"] = "vulkan_1_3 (baremetal)"
        p_vk["stack"]["shader_language"] = "hlsl"
        p_vk["target_platforms"] = ["linux"]
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(Path(tmp), p_vk, {"shaders/wg.hlsl": hlsl_wg})
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc.returncode, 1)
            r = self._parse_receipt(proc)
            reasons = "\n".join(v["reason"] for v in r["shader_check"]["hygiene_violations"])
            self.assertIn("Work Graphs", reasons)

        # Module-only .slang fails when --compile-shaders --require-shader-compilers are passed
        p_mod = _t1_2d_profile(pass_cmd)
        p_mod["stack"]["graphics_api"] = "sdl_gpu"
        p_mod["stack"]["shader_language"] = "slang"
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(Path(tmp), p_mod, {"shaders/common.slang": "module common;\nexport struct Foo { float x; };\n"})
            proc = self._run_verifier([
                str(proj), "--milestone", "M0", "--check-shaders", "shaders",
                "--compile-shaders", "--require-shader-compilers", "--json",
            ])
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            r = self._parse_receipt(proc)
            self.assertEqual(r["shader_check"]["status"], "fail")

        # 2. --module-map unknown module error, inline JSON, src/gfx -> render2d,
        #    src/editor_shell -> editor_app, src/typo unmapped, Program.cs not hijacking src/sim/Program.cs
        p_mm = _t1_2d_profile(pass_cmd)
        p_mm["capabilities"]["editor"] = "embedded_debug_ui"
        p_mm["modules"].append({"name": "editor_app", "layer": 4, "depends_on": ["core", "render2d", "world"], "owns_capabilities": [], "hot_path": False})
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_mm,
                {
                    "src/core/clock.hpp": "#pragma once\n",
                    "src/gfx/sprite.hpp": '#include "core/clock.hpp"\n',
                    "src/runtime_app/main.cpp": '#include "gfx/sprite.hpp"\n',
                    "src/sim/Program.cs": "namespace App { class Runner { void Run() {} } }\n",
                    "src/editor_shell/core/Helpers.cs": "using Core;\nnamespace Editor { class Helpers {} }\n",
                    "src/typo/core.cpp": '#include "core/clock.hpp"\n',
                },
            )
            proc_bad_mm = self._run_verifier([
                str(proj), "--milestone", "M0", "--check-layers", "src",
                "--module-map", '{"src/typo": "nonexistent_mod"}', "--json",
            ])
            self.assertEqual(proc_bad_mm.returncode, 1)
            r_bad_mm = self._parse_receipt(proc_bad_mm)
            self.assertIn("nonexistent_mod", "\n".join(r_bad_mm["errors"]))

            proc_unmapped = self._run_verifier([
                str(proj), "--milestone", "M0", "--check-layers", "src",
                "--module-map", '{"src/gfx": "render2d", "src/editor_shell": "editor_app", "src/sim": "world"}',
                "--json",
            ])
            self.assertEqual(proc_unmapped.returncode, 1)
            r_unmap = self._parse_receipt(proc_unmapped)
            unmap_reasons = [v["reason"] for v in r_unmap["layer_check"]["violations"]]
            self.assertTrue(any("unmapped module path" in s for s in unmap_reasons), unmap_reasons)

            (proj / "src" / "typo" / "core.cpp").unlink()
            proc_ok_mm = self._run_verifier([
                str(proj), "--milestone", "M0", "--check-layers", "src",
                "--module-map", '{"src/gfx": "render2d", "src/editor_shell": "editor_app", "src/sim": "world"}',
                "--json",
            ])
            self.assertEqual(proc_ok_mm.returncode, 0, proc_ok_mm.stdout + proc_ok_mm.stderr)

        # 3. OpenGL ADR with ## Exit Ramp unlocks <GL/glew.h> for opengl_4_6, but does NOT unlock <d3d11.h>
        p_gl = _t1_2d_profile(pass_cmd)
        p_gl["stack"]["graphics_api"] = "opengl_4_6"
        p_gl["adrs"] = [{"id": "ADR-0001", "topic": "rendering", "status": "accepted", "file": "adrs/0001-gl.md"}]
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_gl,
                {
                    ".engine/adrs/0001-gl.md": "# ADR 0001: OpenGL 4.6\n\n## Decision\nUse OpenGL 4.6.\n\n## Exit Ramp\nMigrate to SDL_GPU in M4.\n",
                    "src/render2d/gl_ok.cpp": "#include <GL/glew.h>\n",
                },
            )
            proc_gl_ok = self._run_verifier([str(proj), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc_gl_ok.returncode, 0, proc_gl_ok.stdout + proc_gl_ok.stderr)

            (proj / "src" / "render2d" / "dx11_leak.cpp").write_text("#include <d3d11.h>\n", encoding="utf-8")
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc.returncode, 1)
            r = self._parse_receipt(proc)
            self.assertEqual(r["legacy_trap_check"]["status"], "fail")

        # 4. C# inline Sim.WorldState.Step() & multi-using upward import caught while lowercase locals pass
        p_cs = _t1_2d_profile(pass_cmd)
        p_cs["stack"]["language"] = "csharp"
        p_cs["modules"].append({"name": "sim", "layer": 2, "depends_on": ["core"], "owns_capabilities": [], "hot_path": True})
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_cs,
                {
                    "src/core/Clock.cs": "namespace Core { public static class Clock {} }\n",
                    "src/sim/WorldState.cs": "namespace Sim { public static class WorldState { public static void Step() {} } }\n",
                    "src/render2d/GoodLocals.cs": (
                        "using Core;\nnamespace Render2D { class Batch { int Draw(string world) { var core = 1; var x = core.ToString(); return world.Length + x.Length; } } }\n"
                    ),
                },
            )
            proc_cs_ok = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc_cs_ok.returncode, 0, proc_cs_ok.stdout + proc_cs_ok.stderr)

            (proj / "src" / "render2d" / "Bad.cs").write_text(
                "using Core;\nusing Sim;\nnamespace Render2D { class Bad { void F() { Sim.WorldState.Step(); } } }\n",
                encoding="utf-8",
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc.returncode, 1)
            r = self._parse_receipt(proc)
            self.assertTrue(any(v["to_module"] == "sim" for v in r["layer_check"]["violations"]))

        # 5. Zig std.Thread.Mutex / .lock() / threadlocal / wasm_allocator in hot-path L0..3
        p_zig = _t1_2d_profile(pass_cmd)
        p_zig["stack"]["language"] = "zig"
        p_zig["capabilities"]["threading"] = "fiber_dag"
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_zig,
                {
                    "src/physics/hot.zig": (
                        'const std = @import("std");\n'
                        'threadlocal var tls_cnt: u32 = 0;\n'
                        'var m: std.Thread.Mutex = .{};\n'
                        'pub fn tick() void {\n'
                        '    m.lock();\n'
                        '    const a = std.heap.wasm_allocator;\n'
                        '    _ = a;\n'
                        '}\n'
                    ),
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc.returncode, 1)
            r = self._parse_receipt(proc)
            pats = {v["pattern"] for v in r["legacy_trap_check"]["violations"]}
            self.assertIn("fiber_tls", pats)
            self.assertGreaterEqual(len(r["legacy_trap_check"]["violations"]), 3)

        # 6. Rust self::world::tick() upward import in rhi
        p_rs = _t3_aaa_profile(pass_cmd, language="rust")
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_rs,
                {
                    "crates/rhi/src/lib.rs": "pub fn draw() { self::world::tick(); }\n",
                    "crates/world/src/lib.rs": "pub fn tick() {}\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "crates", "--json"])
            self.assertEqual(proc.returncode, 1)
            r = self._parse_receipt(proc)
            self.assertEqual(r["layer_check"]["violations"][0]["to_module"], "world")

        # 7. C++ LR"(...)" ignored, std::move_only_function & L1..3 chunk_loader fiber_tls caught,
        #    L5 C-ABI traps caught while bitwise & and multi-line if && & pass,
        #    and T2 L4 game_app & L5 editor_abi ImGui banned
        p_t2 = _t3_aaa_profile(pass_cmd, language="c++23")
        p_t2["tier_anchor"] = "T2_modern_3d_aa"
        p_t2["capabilities"]["editor"] = "c_abi_external"
        p_t2["modules"].extend([
            {"name": "chunk_loader", "layer": 2, "depends_on": ["core"], "owns_capabilities": [], "hot_path": False},
            {"name": "game_app", "layer": 4, "depends_on": ["core", "rhi", "world", "chunk_loader"], "owns_capabilities": [], "hot_path": False},
        ])
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_t2,
                {
                    "src/core/raw_ok.cpp": 'const wchar_t* s = LR"(new Foo(); throw 1; std::cout)";\n',
                    "src/physics/fn_bad.cpp": "#include <functional>\nstd::move_only_function<void()> cb;\n",
                    "src/chunk_loader/job.cpp": "thread_local int g_lane = 0;\n",
                    "src/game_app/main.cpp": '#include "imgui.h"\n',
                    "src/editor_abi/bad_api.h": (
                        "#include <expected>\n"
                        '#include "imgui.h"\n'
                        "enum BadEnum : uint32_t { A = 1 };\n"
                        "constexpr int K = 4;\n"
                        "typedef int& IntRef;\n"
                        "static inline int& get_ref(int& x) { return x; }\n"
                        "void f(const struct Bar& b);\n"
                        "void h(struct Item& x);\n"
                    ),
                    "src/editor_abi/good_api.h": (
                        "#include <stdint.h>\n"
                        "static inline uint32_t apply(uint32_t ctx, uint32_t a, uint32_t b) {\n"
                        "    if (a &&\n"
                        "        (b & 1u))\n"
                        "        return ctx & b;\n"
                        "    return 0;\n"
                        "}\n"
                    ),
                },
            )
            proc = self._run_verifier([
                str(proj), "--milestone", "M0", "--check-layers", "src", "--check-hygiene", "src", "--json",
            ])
            self.assertEqual(proc.returncode, 1)
            r = self._parse_receipt(proc)
            layer_files = {v["file"] for v in r["layer_check"]["violations"]}
            self.assertIn("game_app/main.cpp", layer_files)
            self.assertIn("editor_abi/bad_api.h", layer_files)
            hyg_files = {v["file"] for v in r["legacy_trap_check"]["violations"]}
            self.assertNotIn("core/raw_ok.cpp", hyg_files)
            self.assertIn("physics/fn_bad.cpp", hyg_files)
            self.assertIn("chunk_loader/job.cpp", hyg_files)
            bad_api_count = sum(1 for v in r["legacy_trap_check"]["violations"] if v["file"] == "editor_abi/bad_api.h")
            self.assertGreaterEqual(bad_api_count, 6)
            self.assertNotIn("editor_abi/good_api.h", hyg_files)

        # 8. Windows dotted relative .bat and python -c gate
        if os.name == "nt":
            p_win = _t1_2d_profile("python -c \"import sys; sys.exit(0)\"")
            with tempfile.TemporaryDirectory() as tmp:
                proj = _write_project(
                    Path(tmp),
                    p_win,
                    {"build/app.v1.bat": "@echo off\r\nexit /b 0\r\n"},
                )
                p_win["milestones"][0]["headless_gates"].append("build/app.v1 --ok")
                (proj / ".engine" / "profile.json").write_text(json.dumps(p_win, indent=2), encoding="utf-8")
                proc = self._run_verifier([str(proj), "--milestone", "M0", "--run-gates", "--json"])
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_r7_underscore_gapi_slang_sdl_gpu_cabi_and_csharp_precision(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'

        # 1. vulkan_1_3 (baremetal) selects spirv (NOT dxil or metal) under --compile-shaders
        p_vk = _t3_aaa_profile(pass_cmd, language="c++23")
        p_vk["stack"]["graphics_api"] = "vulkan_1_3 (baremetal)"
        p_vk["stack"]["shader_language"] = "hlsl"
        p_vk["target_platforms"] = ["linux"]
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_vk,
                {"shaders/tri.vs.hlsl": "float4 main() : SV_Position { return float4(0, 0, 0, 1); }\n"},
            )
            proc = self._run_verifier([
                str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--compile-shaders", "--json",
            ])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            r = self._parse_receipt(proc)
            targets = {run["target"] for run in r["shader_check"]["compiler_runs"]}
            self.assertTrue(any("spirv" in t for t in targets), targets)
            self.assertFalse(any("dxil" in t or "metal" in t for t in targets), targets)

        # 2. SDL_GPU Slang binding edge cases + compute u-slot order + single-line ';' split + non-VS/FS/CS stages
        p_sdl = _t1_2d_profile(pass_cmd)
        p_sdl["stack"]["graphics_api"] = "sdl_gpu"
        p_sdl["stack"]["shader_language"] = "slang"
        bad_cases = {
            "shaders/s_only.slang": (
                '[[vk::binding(0, 2)]] Sampler2D g_albedo : register(s0, space2);\n'
                '[shader("fragment")] float4 fs_main() : SV_Target { return float4(1, 1, 1, 1); }\n'
            ),
            "shaders/vs_sp0_noreg.slang": (
                '[[vk::binding(0, 0)]] Sampler2D g_disp;\n'
                '[shader("vertex")] float4 vs_main() : SV_Position { return float4(0, 0, 0, 1); }\n'
            ),
            "shaders/slot_mismatch.slang": (
                '[[vk::binding(1, 2)]] Sampler2D g_tex : register(t0, space2) : register(s0, space2);\n'
                '[shader("fragment")] float4 fs_main() : SV_Target { return float4(1, 1, 1, 1); }\n'
            ),
            "shaders/vk_order.slang": (
                '[[vk::binding(1, 2)]] Sampler2D g_tex : register(t0, space2) : register(s0, space2);\n'
                '[[vk::binding(0, 2)]] StructuredBuffer<float4> g_buf : register(t1, space2);\n'
                '[shader("fragment")] float4 fs_main() : SV_Target { return float4(1, 1, 1, 1); }\n'
            ),
            "shaders/mesh_bad.slang": '[shader("mesh")] void ms_main() {}\n',
            "shaders/ray_bad.slang": '[shader("raygeneration")] void rg_main() {}\n',
            "shaders/cs_uorder.slang": (
                '[[vk::binding(0, 1)]] RWStructuredBuffer<float4> rwBuf : register(u0, space1);\n'
                '[[vk::binding(1, 1)]] RWTexture2D<float4> rwTex : register(u1, space1);\n'
                '[shader("compute")] [numthreads(8,8,1)] void cs_main() {}\n'
            ),
            "shaders/oneline_bad.slang": (
                '[[vk::binding(0, 2)]] StructuredBuffer<float4> b : register(t0, space2); [[vk::binding(1, 2)]] Texture2D t : register(t1, space2);\n'
                '[shader("fragment")] float4 fs_main() : SV_Target { return float4(1, 1, 1, 1); }\n'
            ),
        }
        for rel_shader, content in bad_cases.items():
            with tempfile.TemporaryDirectory() as tmp:
                proj = _write_project(Path(tmp), p_sdl, {rel_shader: content})
                proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
                self.assertEqual(proc.returncode, 1, f"{rel_shader} unexpectedly passed: {proc.stdout}")
                r = self._parse_receipt(proc)
                self.assertGreaterEqual(len(r["shader_check"]["hygiene_violations"]), 1, rel_shader)

        # Helper module (stage_count == 0) with u0, space1 passes cleanly
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_sdl,
                {
                    "shaders/helper_cs.slang": (
                        '[[vk::binding(0, 1)]] RWTexture2D<float4> outTex : register(u0, space1);\n'
                        'float4 helper_fn() { return float4(1, 1, 1, 1); }\n'
                    ),
                    "shaders/main.slang": (
                        '[[vk::binding(0, 2)]] Sampler2D tex : register(t0, space2) : register(s0, space2);\n'
                        '[shader("fragment")] float4 fs_main() : SV_Target { return tex.Sample(float2(0, 0)); }\n'
                    ),
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        # 3. Commented // implementing foo; must not bypass --require-shader-compilers
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(Path(tmp), p_sdl, {"shaders/empty.slang": "// implementing shared;\nstruct Foo { float x; };\n"})
            proc = self._run_verifier([
                str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--compile-shaders", "--require-shader-compilers", "--json",
            ])
            self.assertEqual(proc.returncode, 1)

        # 4. Stray .hlsl under shader_language == "wgsl" fails --check-shaders
        p_wgsl = _t1_2d_profile(pass_cmd)
        p_wgsl["stack"]["graphics_api"] = "wgpu"
        p_wgsl["stack"]["shader_language"] = "wgsl"
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(Path(tmp), p_wgsl, {"shaders/stray.hlsl": "float4 PSMain() : SV_Target { return 0; }\n"})
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc.returncode, 1)
            r = self._parse_receipt(proc)
            self.assertIn("wgsl", r["shader_check"]["hygiene_violations"][0]["reason"].lower())

        # 5. L5 C-ABI catches multi-line ref prototype, inline { return x; }, anonymous enum : uint32_t, enum struct;
        #    while standalone else if (a & b) passes
        p_abi = _t3_aaa_profile(pass_cmd, language="c++23")
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_abi,
                {
                    "src/editor_abi/good.h": (
                        "#include <stdint.h>\n"
                        "static inline uint32_t branch_ok(uint32_t a, uint32_t b) {\n"
                        "    if (a == 1) {\n"
                        "        return 1;\n"
                        "    }\n"
                        "    else if (a & b) {\n"
                        "        return a & b;\n"
                        "    }\n"
                        "    return 0;\n"
                        "}\n"
                    ),
                },
            )
            proc_ok = self._run_verifier([str(proj), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stdout + proc_ok.stderr)

            (proj / "src" / "editor_abi" / "bad.h").write_text(
                "void bad_ml(\n"
                "    const struct Foo& bar,\n"
                "    int flags);\n"
                "static inline int bad_inline(int& x) { return x; }\n"
                "enum : uint32_t { ANON_FLAG = 1 };\n"
                "enum struct BadScoped { ZERO = 0 };\n",
                encoding="utf-8",
            )
            proc_bad = self._run_verifier([str(proj), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc_bad.returncode, 1)
            r = self._parse_receipt(proc_bad)
            bad_lines = [v["line"] for v in r["legacy_trap_check"]["violations"] if v["file"] == "editor_abi/bad.h"]
            self.assertGreaterEqual(len(bad_lines), 4, r["legacy_trap_check"]["violations"])

        # 6. Unmasked commented/placeholder Exit Ramp ADR with explicit OpenGL 4.6 text does NOT unlock OpenGL;
        #    Zig RwLock/lockShared, Box2D b2_body.h, cold-path fiber_tls, and non-greedy #include
        p_gl2 = _t1_2d_profile(pass_cmd)
        p_gl2["stack"]["graphics_api"] = "opengl_4_6"
        p_gl2["adrs"] = [{"id": "ADR-0001", "topic": "rendering", "status": "accepted", "file": "adrs/0001-gl.md"}]
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_gl2,
                {
                    ".engine/adrs/0001-gl.md": "# ADR 1: OpenGL 4.6\n\n## Decision\nUse OpenGL 4.6.\n<!--\n## Exit Ramp\nMigrate soon.\n-->\n## Exit Ramp\n<observable metric>\n",
                    "src/render2d/gl.cpp": "#include <GL/gl.h>\n",
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc.returncode, 1)

        p_hyg = _t3_aaa_profile(pass_cmd, language="zig")
        p_hyg["modules"].append({"name": "editor_shell_extra", "layer": 6, "depends_on": ["editor_abi"], "owns_capabilities": [], "hot_path": False})
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_hyg,
                {
                    "src/physics/rw.zig": "var rw: std.Thread.RwLock = .{};\npub fn step() void { rw.lockShared(); }\n",
                    "src/world/box2d_old.cpp": "#include <box2d/b2_body.h>\n",
                    "src/rhi/cold_tls_bypass.cpp": "thread_local int g_slot = 0; // cold-path\n",
                    "src/editor_shell/app.cpp": '#include "editor_shell/core/helper.h"\n',
                    "src/editor_shell/core/helper.h": "#pragma once\n",
                },
            )
            proc = self._run_verifier([
                str(proj), "--milestone", "M0", "--check-layers", "src", "--check-hygiene", "src", "--json",
            ])
            self.assertEqual(proc.returncode, 1)
            r = self._parse_receipt(proc)
            # Non-greedy include: editor_shell/core/helper.h must NOT emit upward/undeclared 'core' import
            self.assertEqual(r["layer_check"]["status"], "pass", r["layer_check"])
            pats = [v["pattern"] for v in r["legacy_trap_check"]["violations"]]
            self.assertIn("zig_lock", pats)
            self.assertIn("legacy_physics_api", pats)
            self.assertIn("fiber_tls", pats)

    def test_r8_hlsl_combined_sampler_csharp_props_and_p2_polish(self) -> None:
        pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'

        # 1. HLSL SDL_GPU [[vk::combinedImageSampler]] 1-pair (Texture2D before SamplerState) and 2-pair pass live dxc
        p_hlsl_sdl = _t1_2d_profile(pass_cmd)
        p_hlsl_sdl["stack"]["graphics_api"] = "sdl_gpu"
        p_hlsl_sdl["stack"]["shader_language"] = "hlsl"
        hlsl_1pair = (
            "#if defined(__spirv__)\n"
            "[[vk::combinedImageSampler]] [[vk::binding(0, 2)]]\n"
            "#endif\n"
            "Texture2D<float4> g_albedo : register(t0, space2);\n"
            "#if defined(__spirv__)\n"
            "[[vk::combinedImageSampler]] [[vk::binding(0, 2)]]\n"
            "#endif\n"
            "SamplerState g_samp : register(s0, space2);\n"
            "float4 PSMain() : SV_Target { return g_albedo.Sample(g_samp, float2(0.5, 0.5)); }\n"
        )
        hlsl_2pair = (
            "#if defined(__spirv__)\n[[vk::combinedImageSampler]] [[vk::binding(0, 2)]]\n#endif\n"
            "Texture2D<float4> g_albedo : register(t0, space2);\n"
            "#if defined(__spirv__)\n[[vk::combinedImageSampler]] [[vk::binding(0, 2)]]\n#endif\n"
            "SamplerState g_s0 : register(s0, space2);\n"
            "#if defined(__spirv__)\n[[vk::combinedImageSampler]] [[vk::binding(1, 2)]]\n#endif\n"
            "Texture2D<float4> g_norm : register(t1, space2);\n"
            "#if defined(__spirv__)\n[[vk::combinedImageSampler]] [[vk::binding(1, 2)]]\n#endif\n"
            "SamplerState g_s1 : register(s1, space2);\n"
            "float4 PSMain() : SV_Target { return g_albedo.Sample(g_s0, float2(0, 0)) + g_norm.Sample(g_s1, float2(0, 0)); }\n"
        )
        for name, src in (("one.ps.hlsl", hlsl_1pair), ("two.ps.hlsl", hlsl_2pair)):
            with tempfile.TemporaryDirectory() as tmp:
                proj = _write_project(Path(tmp), p_hlsl_sdl, {f"shaders/{name}": src})
                proc = self._run_verifier([
                    str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--compile-shaders", "--json",
                ])
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                r = self._parse_receipt(proc)
                self.assertEqual(r["shader_check"]["status"], "pass", r["shader_check"])

        # 2. C# nested PascalCase property chains (snap.Audio.Volume, this.Physics.Paused, ctx.World.ViewportSize) PASS
        p_cs = _t3_aaa_profile(pass_cmd, language="csharp")
        p_cs["modules"].append({"name": "render2d", "layer": 1, "depends_on": ["core"], "owns_capabilities": [], "hot_path": True})
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_cs,
                {
                    "src/core/Clock.cs": "namespace Core { public class Clock {} }\n",
                    "src/render2d/Batch.cs": (
                        "using Core;\nnamespace Render2D {\n"
                        "  class Batch { float Size(dynamic ctx) { return ctx.World.ViewportSize; } }\n"
                        "}\n"
                    ),
                    "src/editor_shell/Panel.cs": (
                        "using EditorAbi;\nnamespace EditorShell {\n"
                        "  class Panel { dynamic Physics => null; bool Check(dynamic snap) { return snap.Audio.Volume > 0 && this.Physics.Paused; } }\n"
                        "}\n"
                    ),
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-layers", "src", "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        # 3. Slang sdl_gpu space0 static SPIR-V check, Sampler2DArrayShadow, struct Helper { Sampler2D },
        #    Linux-only vk::binding gap & CS space1 inverted u-order
        p_sl = _t1_2d_profile(pass_cmd)
        p_sl["stack"]["graphics_api"] = "sdl_gpu"
        p_sl["stack"]["shader_language"] = "slang"
        for rel, body in (
            ("shaders/sp0_no_vk.slang", 'Sampler2D disp : register(t0, space0) : register(s0, space0);\n[shader("vertex")] float4 vs() : SV_Position { return 0; }\n'),
            ("shaders/arr_shadow.slang", '[[vk::binding(0, 2)]] Sampler2DArrayShadow sh : register(t0, space2);\n[shader("fragment")] float4 fs() : SV_Target { return 0; }\n'),
            ("shaders/vk_gap.slang", '[[vk::binding(1, 2)]] Sampler2D t : register(t0, space2) : register(s0, space2);\n[shader("fragment")] float4 fs() : SV_Target { return 0; }\n'),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                proj = _write_project(Path(tmp), p_sl, {rel: body})
                proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
                self.assertEqual(proc.returncode, 1, rel)

        p_lin = _t1_2d_profile(pass_cmd)
        p_lin["target_platforms"] = ["linux"]
        p_lin["stack"]["graphics_api"] = "sdl_gpu"
        p_lin["stack"]["shader_language"] = "slang"
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_lin,
                {
                    "shaders/cs_vk_bad.slang": (
                        '[[vk::binding(0, 1)]] RWStructuredBuffer<float4> b;\n'
                        '[[vk::binding(1, 1)]] RWTexture2D<float4> t;\n'
                        '[shader("compute")] [numthreads(8,8,1)] void cs() {}\n'
                    ),
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc.returncode, 1)

        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_sl,
                {
                    "shaders/struct_ok.slang": (
                        'struct Helper {\n    Sampler2D tex;\n};\n'
                        '[[vk::binding(0, 2)]] Sampler2D mainTex : register(t0, space2) : register(s0, space2);\n'
                        '[shader("fragment")] float4 fs() : SV_Target { return mainTex.Sample(float2(0, 0)); }\n'
                    ),
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-shaders", "shaders", "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        # 4. L5 C-ABI catches struct Derived : Base and callback fn ptr with int&
        p_abi2 = _t3_aaa_profile(pass_cmd, language="c++23")
        with tempfile.TemporaryDirectory() as tmp:
            proj = _write_project(
                Path(tmp),
                p_abi2,
                {
                    "src/editor_abi/derived.h": (
                        "struct Base { int x; };\n"
                        "struct Derived : Base { int y; };\n"
                        "int abi_bad_cb(void (*cb)(int& x));\n"
                    ),
                },
            )
            proc = self._run_verifier([str(proj), "--milestone", "M0", "--check-hygiene", "src", "--json"])
            self.assertEqual(proc.returncode, 1)
            r = self._parse_receipt(proc)
            self.assertEqual(len(r["legacy_trap_check"]["violations"]), 2, r["legacy_trap_check"])


if __name__ == "__main__":
    unittest.main()
