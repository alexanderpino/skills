import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
VALIDATOR = SCRIPT_DIR / "validate_contract.py"


def _make_adr_text(title: str = "Decision", exit_ramp: bool = True) -> str:
    lines = [
        f"# ADR-0001: {title}",
        "",
        "- **Status:** accepted",
        "- **Date:** 2026-12-17",
        "- **Scope:** architecture",
        "",
        "## Context",
        "Project requires an explicit technical boundary.",
        "",
        "## Decision",
        "Accept the bounded architectural decision.",
        "",
        "## Alternatives Considered",
        "- **Default:** Rejected for project constraints.",
        "",
        "## Invariant & Budget Impact",
        "- Preserves one-way DAG and zero hot-path allocations.",
        "",
    ]
    if exit_ramp:
        lines.extend([
            "## Exit Ramp",
            "- **Trigger to reverse:** Exceeds budget by >20% or platform blocker.",
            "- **Bounded migration path:** Swap implementation behind seam.",
        ])
    return "\n".join(lines) + "\n"


def _t0_profile() -> dict:
    return {
        "schema_version": "1.0",
        "project_name": "JamDot",
        "mode": "greenfield",
        "goal_lens": "ship_game",
        "team": {"size": 1, "timeline_months": 1.0, "experience": "indie"},
        "tier_anchor": "T0_minimal_2d",
        "target_platforms": ["windows", "linux"],
        "stack": {
            "language": "c++23",
            "build_system": "cmake",
            "graphics_api": "sdl_renderer",
            "shader_language": "none",
            "windowing": "sdl3",
            "physics": "custom_aabb",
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
            "world_scale": "single_screen",
            "streaming": False,
            "large_world_coords": False,
            "threading": "single_thread",
            "physics": "aabb_grid",
            "water_terrain_seam": "none",
            "determinism": "fixed_step",
            "networking": "none",
            "audio": "basic_mixer",
            "editor": "hot_reload_data",
        },
        "budgets": {
            "frame_time_ms": 16.6,
            "sim_hz": 60,
            "ram_mb": 256,
            "vram_mb": 128,
            "streaming_io_mb_s": 0,
            "hot_path_allocs_per_frame": 0,
        },
        "modules": [
            {"name": "core", "layer": 0, "depends_on": [], "owns_capabilities": ["determinism", "threading"], "hot_path": True},
            {"name": "render2d", "layer": 1, "depends_on": ["core"], "owns_capabilities": ["dimension", "rendering_pipeline"], "hot_path": True},
            {"name": "audio", "layer": 2, "depends_on": ["core"], "owns_capabilities": ["audio"], "hot_path": False},
            {"name": "sim", "layer": 3, "depends_on": ["core"], "owns_capabilities": ["physics", "world_scale"], "hot_path": True},
            {"name": "game_app", "layer": 4, "depends_on": ["core", "render2d", "audio", "sim"], "owns_capabilities": ["editor"], "hot_path": False},
        ],
        "milestones": [
            {
                "id": "M0",
                "title": "Headless sim and sprite smoke frame",
                "delivers_capabilities": ["determinism", "threading", "dimension", "rendering_pipeline"],
                "headless_gates": ["ctest --output-on-failure -R fixed_step_determinism", "jamdot --headless --frames 120 --verify-hash"],
                "non_goals": ["networking", "3d"],
            },
            {
                "id": "M1",
                "title": "AABB collisions, audio mixer, hot reload",
                "delivers_capabilities": ["physics", "world_scale", "audio", "editor"],
                "headless_gates": ["ctest --output-on-failure -R aabb_audio_reload"],
                "non_goals": ["streaming"],
            },
        ],
        "adrs": [],
    }


def _t1_rollback_profile() -> dict:
    p = _t0_profile()
    p["project_name"] = "PixelFighter"
    p["tier_anchor"] = "T1_modern_2d"
    p["team"] = {"size": 2, "timeline_months": 12.0, "experience": "indie"}
    p["stack"]["graphics_api"] = "sdl_gpu"
    p["stack"]["shader_language"] = "slang"
    p["capabilities"].update({
        "rendering_pipeline": "2d_lit",
        "world_scale": "level_load",
        "physics": "aabb_grid",
        "determinism": "bit_exact_rollback",
        "networking": "deterministic_rollback",
        "editor": "embedded_debug_ui",
    })
    p["modules"].append({
        "name": "netcode",
        "layer": 2,
        "depends_on": ["core"],
        "owns_capabilities": ["networking"],
        "hot_path": True,
    })
    p["modules"][-2]["depends_on"] = ["core", "netcode"]
    p["milestones"].append({
        "id": "M2",
        "title": "Bit-exact rollback verification",
        "delivers_capabilities": ["networking"],
        "headless_gates": ["pixelfighter_tests --gtest_filter=Rollback.DesyncFree600Frames"],
        "non_goals": ["3d"],
    })
    return p


def _t3_rd_renderer_profile() -> dict:
    return {
        "schema_version": "1.0",
        "project_name": "VisBench2027",
        "mode": "greenfield",
        "goal_lens": "engine_rd",
        "team": {"size": 1, "timeline_months": 9.0, "experience": "veteran"},
        "tier_anchor": "T3_2027_3d_aaa",
        "target_platforms": ["windows", "linux"],
        "stack": {
            "language": "rust",
            "build_system": "cargo",
            "graphics_api": "wgpu",
            "shader_language": "slang",
            "windowing": "winit",
            "physics": "none",
            "audio": "none",
            "ecs_or_world": "sparse_array",
            "editor_strategy": "none",
        },
        "capabilities": {
            "dimension": "3d",
            "rendering_pipeline": "gpu_driven_visbuffer",
            "meshlets": True,
            "virtual_shadow_maps": True,
            "rtgi": "none",
            "pbr_materials": True,
            "upscaling_seam": "taa",
            "world_scale": "level_load",
            "streaming": False,
            "large_world_coords": False,
            "threading": "worker_pool",
            "physics": "none",
            "water_terrain_seam": "none",
            "determinism": "fixed_step",
            "networking": "none",
            "audio": "none",
            "editor": "none",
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
            {"name": "rhi_fg", "layer": 1, "depends_on": ["core"], "owns_capabilities": ["dimension", "rendering_pipeline", "meshlets"], "hot_path": True},
            {"name": "lighting_vsm", "layer": 2, "depends_on": ["core", "rhi_fg"], "owns_capabilities": ["virtual_shadow_maps", "pbr_materials", "upscaling_seam"], "hot_path": True},
            {"name": "scene", "layer": 3, "depends_on": ["core"], "owns_capabilities": ["world_scale"], "hot_path": True},
            {"name": "bench_app", "layer": 4, "depends_on": ["core", "rhi_fg", "lighting_vsm", "scene"], "owns_capabilities": [], "hot_path": False},
        ],
        "milestones": [
            {
                "id": "M0",
                "title": "Render graph and HZB visbuffer vertical slice",
                "delivers_capabilities": ["threading", "determinism", "dimension", "rendering_pipeline", "meshlets", "world_scale"],
                "headless_gates": ["cargo test --release -- visbuffer_hzb_golden_diff"],
                "non_goals": ["networking", "physics", "audio", "editor"],
            },
            {
                "id": "M1",
                "title": "VSM page cache, PBR VisBuffer decode, and TAA seam",
                "delivers_capabilities": ["virtual_shadow_maps", "pbr_materials", "upscaling_seam"],
                "headless_gates": ["cargo test --release -- vsm_pbr_taa_headless_gate"],
                "non_goals": ["multiplayer"],
            },
        ],
        "adrs": [
            {"id": "ADR-0001", "file": "adrs/0001-rust-wgpu-stack.md", "status": "accepted", "topic": "stack"}
        ],
    }


def _t3_studio_open_world_profile() -> dict:
    return {
        "schema_version": "1.0",
        "project_name": "HorizonFrontier",
        "mode": "greenfield",
        "goal_lens": "ship_game",
        "team": {"size": 24, "timeline_months": 36.0, "experience": "studio"},
        "tier_anchor": "T3_2027_3d_aaa",
        "target_platforms": ["windows", "linux", "console"],
        "stack": {
            "language": "c++23",
            "build_system": "cmake",
            "graphics_api": "vulkan + dx12",
            "shader_language": "slang",
            "windowing": "sdl3",
            "physics": "jolt",
            "audio": "wwise",
            "ecs_or_world": "archetype_ecs",
            "editor_strategy": "out_of_process_c_abi",
        },
        "capabilities": {
            "dimension": "3d",
            "rendering_pipeline": "gpu_driven_visbuffer",
            "meshlets": True,
            "virtual_shadow_maps": True,
            "rtgi": "hardware",
            "pbr_materials": True,
            "upscaling_seam": "temporal_neural",
            "world_scale": "open_world",
            "streaming": True,
            "large_world_coords": True,
            "threading": "fiber_dag",
            "physics": "3d_rigid",
            "water_terrain_seam": "water_and_terrain",
            "determinism": "fixed_step",
            "networking": "coop_relay",
            "audio": "spatial_bus",
            "editor": "c_abi_external",
        },
        "budgets": {
            "frame_time_ms": 16.6,
            "sim_hz": 60,
            "ram_mb": 12288,
            "vram_mb": 6144,
            "streaming_io_mb_s": 800,
            "hot_path_allocs_per_frame": 0,
        },
        "modules": [
            {"name": "core_jobs", "layer": 0, "depends_on": [], "owns_capabilities": ["threading", "determinism"], "hot_path": True},
            {"name": "rhi_fg", "layer": 1, "depends_on": ["core_jobs"], "owns_capabilities": ["dimension", "rendering_pipeline", "meshlets"], "hot_path": True},
            {"name": "render_features", "layer": 2, "depends_on": ["core_jobs", "rhi_fg"], "owns_capabilities": ["virtual_shadow_maps", "rtgi", "pbr_materials", "upscaling_seam"], "hot_path": True},
            {"name": "streaming", "layer": 2, "depends_on": ["core_jobs", "rhi_fg"], "owns_capabilities": ["streaming", "large_world_coords", "world_scale"], "hot_path": True},
            {"name": "physics_audio_net", "layer": 2, "depends_on": ["core_jobs"], "owns_capabilities": ["physics", "water_terrain_seam", "audio", "networking"], "hot_path": True},
            {"name": "world", "layer": 3, "depends_on": ["core_jobs", "streaming", "physics_audio_net"], "owns_capabilities": [], "hot_path": True},
            {"name": "runtime_app", "layer": 4, "depends_on": ["core_jobs", "rhi_fg", "render_features", "world"], "owns_capabilities": [], "hot_path": False},
            {"name": "editor_abi", "layer": 5, "depends_on": ["runtime_app"], "owns_capabilities": [], "hot_path": False},
            {"name": "editor_shell", "layer": 6, "depends_on": ["editor_abi"], "owns_capabilities": ["editor"], "hot_path": False},
        ],
        "milestones": [
            {
                "id": "M0",
                "title": "Job DAG, LWC streaming FSM, headless smoke",
                "delivers_capabilities": ["threading", "determinism", "streaming", "large_world_coords", "world_scale"],
                "headless_gates": ["ctest --output-on-failure -R streaming_lwc_residency"],
                "non_goals": ["rtgi"],
            },
            {
                "id": "M1",
                "title": "GPU-driven VisBuffer, VSM, RTGI, PBR, Water/Terrain, Upscaling",
                "delivers_capabilities": ["dimension", "rendering_pipeline", "meshlets", "virtual_shadow_maps", "rtgi", "pbr_materials", "upscaling_seam", "physics", "water_terrain_seam"],
                "headless_gates": ["ctest --output-on-failure -R visbuffer_vsm_rtgi_water_soak"],
                "non_goals": [],
            },
            {
                "id": "M2",
                "title": "Coop relay, spatial audio, C-ABI external editor",
                "delivers_capabilities": ["networking", "audio", "editor"],
                "headless_gates": ["ctest --output-on-failure -R abi_coop_audio_gate"],
                "non_goals": [],
            },
        ],
        "adrs": [],
    }


def _write_contract(root: Path, profile: dict, adrs: dict[str, str] | None = None,
                    include_arch: bool = True, include_roadmap: bool = True) -> Path:
    engine_dir = root / ".engine"
    engine_dir.mkdir(parents=True, exist_ok=True)
    (engine_dir / "profile.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    if include_arch:
        (engine_dir / "architecture.md").write_text("# Architecture\n\nLaws and module boundaries.\n", encoding="utf-8")
    if include_roadmap:
        (engine_dir / "roadmap.md").write_text("# Roadmap\n\nVertical slices.\n", encoding="utf-8")
    for rel, content in (adrs or {}).items():
        target = engine_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return engine_dir


class ValidateContractTests(unittest.TestCase):
    def _run_validator(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(VALIDATOR), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def _assert_fails(self, profile: dict, expected_substr: str, adrs: dict[str, str] | None = None,
                      include_arch: bool = True, include_roadmap: bool = True) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), profile, adrs=adrs,
                                         include_arch=include_arch, include_roadmap=include_roadmap)
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertNotEqual(proc.returncode, 0, f"Expected failure containing '{expected_substr}', got pass: {proc.stdout}")
            combined = proc.stdout + "\n" + proc.stderr
            self.assertIn(expected_substr.lower(), combined.lower())

    def test_valid_profiles_pass(self) -> None:
        cases = [
            ("T0", _t0_profile(), {}),
            ("T1_rollback", _t1_rollback_profile(), {}),
            ("T3_rd", _t3_rd_renderer_profile(), {"adrs/0001-rust-wgpu-stack.md": _make_adr_text("Rust + wgpu stack")}),
            ("T3_studio", _t3_studio_open_world_profile(), {}),
        ]
        for label, profile, adrs in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                engine_dir = _write_contract(Path(tmp), profile, adrs=adrs)
                proc = self._run_validator([str(engine_dir), "--json"])
                self.assertEqual(proc.returncode, 0, f"{label} failed: {proc.stdout} {proc.stderr}")
                payload = json.loads(proc.stdout)
                self.assertTrue(payload["valid"])
                self.assertEqual(payload["errors"], [])

    def test_rejects_cyclic_module_dag(self) -> None:
        p = _t0_profile()
        p["modules"][0]["depends_on"] = ["core"]
        self._assert_fails(p, "cycle")

    def test_rejects_upward_layer_dependency(self) -> None:
        p = _t0_profile()
        p["modules"][0]["depends_on"] = ["render2d"]
        self._assert_fails(p, "layer")

    def test_rejects_editor_bypassing_abi_and_runtime_depending_on_editor(self) -> None:
        p = _t3_studio_open_world_profile()
        p["modules"][-1]["depends_on"] = ["world"]
        self._assert_fails(p, "editor")

        p2 = _t3_studio_open_world_profile()
        p2["modules"][5]["depends_on"].append("editor_abi")
        self._assert_fails(p2, "layer")

        p3 = _t3_studio_open_world_profile()
        p3["modules"] = [m for m in p3["modules"] if m["layer"] < 5]
        p3["modules"][-1]["owns_capabilities"] = ["editor"]
        self._assert_fails(p3, "layer-5")

        p4 = _t3_studio_open_world_profile()
        p4["modules"][-1]["depends_on"] = []
        self._assert_fails(p4, "must depend")

    def test_rejects_nonzero_hot_path_allocs(self) -> None:
        p = _t0_profile()
        p["budgets"]["hot_path_allocs_per_frame"] = 12
        self._assert_fails(p, "hot_path_allocs_per_frame")

    def test_rejects_2d_with_3d_capabilities(self) -> None:
        for key, val in [
            ("meshlets", True),
            ("virtual_shadow_maps", True),
            ("rtgi", "hardware"),
            ("rendering_pipeline", "gpu_driven_visbuffer"),
            ("physics", "3d_rigid"),
        ]:
            with self.subTest(key=key):
                p = _t0_profile()
                p["capabilities"][key] = val
                self._assert_fails(p, "2d")

    def test_rejects_open_world_without_streaming_lwc_or_budgets(self) -> None:
        p = _t3_studio_open_world_profile()
        p["capabilities"]["streaming"] = False
        self._assert_fails(p, "streaming")

        p2 = _t3_studio_open_world_profile()
        p2["capabilities"]["large_world_coords"] = False
        self._assert_fails(p2, "large_world_coords")

        p3 = _t3_studio_open_world_profile()
        p3["budgets"]["streaming_io_mb_s"] = 0
        self._assert_fails(p3, "streaming_io_mb_s")

    def test_rejects_threading_web_and_rollback_contradictions(self) -> None:
        p = _t3_studio_open_world_profile()
        p["capabilities"]["threading"] = "single_thread"
        self._assert_fails(p, "single_thread")

        p2 = _t0_profile()
        p2["target_platforms"] = ["web"]
        p2["stack"]["graphics_api"] = "vulkan"
        self._assert_fails(p2, "web")

        p3 = _t1_rollback_profile()
        p3["capabilities"]["determinism"] = "none"
        self._assert_fails(p3, "bit_exact_rollback")

    def test_solo_ship_game_full_t3_requires_scope_acknowledgement_adr(self) -> None:
        p = _t3_studio_open_world_profile()
        p["team"] = {"size": 1, "timeline_months": 12.0, "experience": "indie"}
        self._assert_fails(p, "feasibility")

        p_ack = copy.deepcopy(p)
        p_ack["feasibility"] = {
            "verdict": "acknowledged_risk",
            "notes": "User explicitly accepted multi-year solo risk after pushback.",
            "scope_adr": "ADR-0001",
        }
        p_ack["adrs"] = [{"id": "ADR-0001", "file": "adrs/0001-solo-t3-risk.md", "status": "accepted", "topic": "scope"}]
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_ack, adrs={"adrs/0001-solo-t3-risk.md": _make_adr_text("Solo T3 Risk")})
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertEqual(proc.returncode, 0, f"Expected acknowledged solo T3 to pass: {proc.stdout}")

    def test_rejects_unowned_or_undelivered_capability(self) -> None:
        p = _t0_profile()
        p["modules"][3]["owns_capabilities"] = []
        self._assert_fails(p, "physics")

        p2 = _t0_profile()
        p2["milestones"][1]["delivers_capabilities"] = ["world_scale", "audio", "editor"]
        self._assert_fails(p2, "physics")

    def test_rejects_empty_or_vague_headless_gates(self) -> None:
        p = _t0_profile()
        p["milestones"][0]["headless_gates"] = []
        self._assert_fails(p, "headless_gates")

        for prose_gate in (
            "visual inspection looks good",
            "verify it works",
            "make sure it renders",
            "go verify shaders",
        ):
            with self.subTest(gate=prose_gate):
                p2 = _t0_profile()
                p2["milestones"][0]["headless_gates"] = [prose_gate]
                self._assert_fails(p2, "runnable")

        for valid_cmd in (
            "pytest",
            "python test_sim.py",
            "python3 check.py",
            "run_tests.exe",
            "go test ./...",
            '"build/bin/headless test.exe" --frames 60',
        ):
            with self.subTest(cmd=valid_cmd), tempfile.TemporaryDirectory() as tmp:
                p4 = _t0_profile()
                p4["milestones"][0]["headless_gates"] = [valid_cmd]
                engine_dir = _write_contract(Path(tmp), p4)
                proc = self._run_validator([str(engine_dir), "--json"])
                self.assertEqual(proc.returncode, 0, f"Valid runner '{valid_cmd}' should pass: {proc.stdout}")

    def test_rejects_layer_above_maximum_dx12_dual_platform_and_legacy_traps(self) -> None:
        # layer > 6 bypasses C-ABI check unless schema maximum is enforced
        p_layer7 = _t3_studio_open_world_profile()
        p_layer7["modules"][-1]["layer"] = 7
        self._assert_fails(p_layer7, "<= 6")

        # dx12 on windows + linux fails unless cross-platform API is paired
        p_dx12_dual = _t3_studio_open_world_profile()
        p_dx12_dual["target_platforms"] = ["windows", "linux"]
        p_dx12_dual["stack"]["graphics_api"] = "dx12"
        self._assert_fails(p_dx12_dual, "linux")

        p_multi_gapi = _t3_studio_open_world_profile()
        p_multi_gapi["target_platforms"] = ["windows", "linux"]
        p_multi_gapi["stack"]["graphics_api"] = "vulkan + dx12"
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_multi_gapi)
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertEqual(proc.returncode, 0, f"Dual backend vulkan+dx12 should pass: {proc.stdout}")

        # 'baremetal' custom backend string must NOT false-trigger 'metal' check
        p_bare = _t0_profile()
        p_bare["team"]["timeline_months"] = 2.0
        p_bare["target_platforms"] = ["linux"]
        p_bare["stack"]["graphics_api"] = "baremetal"
        p_bare["stack"]["shader_language"] = "slang"
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_bare)
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)

        # Web-only + 'vulkan + gl' fails cleanly
        p_web_vk = _t0_profile()
        p_web_vk["team"]["timeline_months"] = 4.0
        p_web_vk["target_platforms"] = ["web"]
        p_web_vk["stack"]["graphics_api"] = "vulkan + gl"
        self._assert_fails(p_web_vk, "web")

        # 2D constraints: no pbr_materials, no water_and_terrain, 2d_lit needs vram_mb > 0
        p_2d_pbr = _t0_profile()
        p_2d_pbr["capabilities"]["pbr_materials"] = True
        self._assert_fails(p_2d_pbr, "pbr_materials")

        p_2d_water = _t0_profile()
        p_2d_water["capabilities"]["water_terrain_seam"] = "water_and_terrain"
        self._assert_fails(p_2d_water, "water_and_terrain")

        p_2dlit_zero = _t1_rollback_profile()
        p_2dlit_zero["budgets"]["vram_mb"] = 0
        self._assert_fails(p_2dlit_zero, "vram_mb")

        # Legacy training-data traps require explicit ADR (snake_case + space-separated)
        for slot, val, topic in [
            ("graphics_api", "opengl", "rendering"),
            ("graphics_api", "DirectX 11", "rendering"),
            ("shader_language", "glsl", "rendering"),
            ("physics", "bullet", "physics"),
            ("physics", "Box2D v2", "physics"),
            ("physics", "PhysX 3", "physics"),
        ]:
            with self.subTest(legacy=f"{slot}={val}"):
                p_leg = _t0_profile()
                p_leg["team"]["timeline_months"] = 2.0
                if slot == "graphics_api":
                    p_leg["stack"]["shader_language"] = "hlsl"
                    if "11" in val:
                        p_leg["target_platforms"] = ["windows"]
                elif slot == "shader_language":
                    p_leg["stack"]["graphics_api"] = "sdl_gpu"
                elif slot == "physics":
                    if "box2d" in val.lower():
                        p_leg["team"]["timeline_months"] = 3.0
                        p_leg["capabilities"]["physics"] = "2d_rigid"
                    else:
                        p_leg["team"]["timeline_months"] = 20.0
                        p_leg["capabilities"]["dimension"] = "3d"
                        p_leg["capabilities"]["rendering_pipeline"] = "forward_plus"
                        p_leg["capabilities"]["physics"] = "3d_rigid"
                        p_leg["stack"]["graphics_api"] = "vulkan"
                        p_leg["stack"]["shader_language"] = "hlsl"
                p_leg["stack"][slot] = val
                self._assert_fails(p_leg, "legacy")

                p_leg_ok = copy.deepcopy(p_leg)
                p_leg_ok["adrs"] = [{"id": "ADR-0001", "file": "adrs/0001-legacy.md", "status": "accepted", "topic": topic}]
                with tempfile.TemporaryDirectory() as tmp:
                    engine_dir = _write_contract(Path(tmp), p_leg_ok, adrs={"adrs/0001-legacy.md": _make_adr_text(f"Legacy {slot} {val}")})
                    proc = self._run_validator([str(engine_dir), "--json"])
                    self.assertEqual(proc.returncode, 0, f"Legacy {slot}={val} with ADR should pass: {proc.stdout}")

        # Simulate POSIX shlex quote stripping to prevent Windows-only regressions
        from unittest import mock
        import validate_contract as vc
        with mock.patch.object(vc.os, "name", "posix"):
            self.assertTrue(vc._is_runnable_gate('"build/bin/headless test.exe" --frames 60'))
            self.assertFalse(vc._is_runnable_gate('"unquoted prose check"'))

        # Chunked streaming still requires positive streaming_io_mb_s
        p_chunk = _t1_rollback_profile()
        p_chunk["capabilities"]["world_scale"] = "chunked"
        p_chunk["capabilities"]["streaming"] = True
        p_chunk["capabilities"]["threading"] = "worker_pool"
        p_chunk["budgets"]["streaming_io_mb_s"] = 0
        self._assert_fails(p_chunk, "streaming_io_mb_s")

    def test_detects_multi_node_cycle_and_vram_and_stack_symmetry(self) -> None:
        # 3-module cycle at same layer: render2d -> audio -> net -> render2d
        p_cyc = _t1_rollback_profile()
        p_cyc["modules"][1]["layer"] = 2
        p_cyc["modules"][1]["depends_on"] = ["core", "audio"]
        p_cyc["modules"][2]["depends_on"] = ["core", "netcode"]
        p_cyc["modules"][5]["depends_on"] = ["core", "render2d"]
        self._assert_fails(p_cyc, "cycle detected")

        p_vram25 = _t1_rollback_profile()
        p_vram25["capabilities"]["dimension"] = "2.5d"
        p_vram25["budgets"]["vram_mb"] = 0
        self._assert_fails(p_vram25, "vram_mb")

        p_vram3 = _t3_rd_renderer_profile()
        p_vram3["budgets"]["vram_mb"] = 0
        self._assert_fails(p_vram3, "vram_mb")

        p_metal = _t3_studio_open_world_profile()
        p_metal["target_platforms"] = ["windows", "linux"]
        p_metal["stack"]["graphics_api"] = "metal"
        self._assert_fails(p_metal, "metal")

        p_aud = _t0_profile()
        p_aud["stack"]["audio"] = "none"
        self._assert_fails(p_aud, "stack.audio")

        p_ed = _t0_profile()
        p_ed["stack"]["editor_strategy"] = "none"
        self._assert_fails(p_ed, "stack.editor_strategy")

        p_imgui = _t1_rollback_profile()
        p_imgui["modules"][3]["layer"] = 2
        p_imgui["modules"][3]["owns_capabilities"].append("editor")
        p_imgui["modules"][4]["owns_capabilities"] = []
        self._assert_fails(p_imgui, "layer >= 4")

        p_det = _t0_profile()
        p_det["capabilities"]["determinism"] = "none"
        self._assert_fails(p_det, "determinism")

        p_scope_topic = _t3_studio_open_world_profile()
        p_scope_topic["team"] = {"size": 1, "timeline_months": 12.0, "experience": "indie"}
        p_scope_topic["feasibility"] = {"verdict": "acknowledged_risk", "notes": "Risk accepted.", "scope_adr": "ADR-0001"}
        p_scope_topic["adrs"] = [{"id": "ADR-0001", "file": "adrs/0001-risk.md", "status": "accepted", "topic": "architecture"}]
        self._assert_fails(p_scope_topic, "topic 'scope'", adrs={"adrs/0001-risk.md": _make_adr_text("Risk")})

        p_placeholder = _t3_rd_renderer_profile()
        self._assert_fails(
            p_placeholder,
            "exit ramp",
            adrs={
                "adrs/0001-rust-wgpu-stack.md": "# ADR-0001\n\n## Exit Ramp\n- **Trigger to reverse:** <observable metric>\n- **Bounded migration path:** <how to swap>\n"
            },
        )

        p_cpp_alias = _t0_profile()
        p_cpp_alias["stack"]["language"] = "c++"
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_cpp_alias)
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertEqual(proc.returncode, 0, f"Canonical c++ alias should pass: {proc.stdout}")

    def test_engine_rd_overloaded_slice_collision_requires_scope_adr(self) -> None:
        p = _t3_studio_open_world_profile()
        p["goal_lens"] = "engine_rd"
        p["team"] = {"size": 1, "timeline_months": 6.0, "experience": "veteran"}
        self._assert_fails(p, "150% of engine_rd capacity")

    def test_rejects_symmetric_dimension_meshlet_platform_and_custom_renderer_issues(self) -> None:
        p = _t3_studio_open_world_profile()
        p["capabilities"]["rendering_pipeline"] = "sprite_batch"
        self._assert_fails(p, "3d dimension incompatible")

        p2 = _t3_studio_open_world_profile()
        p2["capabilities"]["physics"] = "2d_rigid"
        self._assert_fails(p2, "2d_rigid")

        p3 = _t1_rollback_profile()
        p3["capabilities"]["dimension"] = "2.5d"
        p3["capabilities"]["meshlets"] = True
        self._assert_fails(p3, "2.5d")

        p4 = _t3_studio_open_world_profile()
        p4["capabilities"]["rendering_pipeline"] = "forward_plus"
        self._assert_fails(p4, "meshlets incompatible")

        p5 = _t3_studio_open_world_profile()
        p5["target_platforms"] = ["linux"]
        p5["stack"]["graphics_api"] = "dx12"
        self._assert_fails(p5, "dx12")

        p6 = _t1_rollback_profile()
        p6["stack"]["physics"] = "none"
        self._assert_fails(p6, "stack.physics")

        p7 = _t0_profile()
        p7["capabilities"]["rendering_pipeline"] = "custom_renderer"
        self._assert_fails(p7, "custom_renderer")

    def test_rejects_dangling_scope_adr_traversal_duplicate_ids_and_nan(self) -> None:
        p = _t0_profile()
        p["feasibility"] = {"verdict": "acknowledged_risk", "notes": "Custom check.", "scope_adr": "ADR-9999"}
        self._assert_fails(p, "scope_adr")

        # Valid 2D chunked streaming uses lower streaming cost (1.5 pm) than 3D open-world (4.5 pm)
        import validate_contract as vc
        p_2d_stream = _t0_profile()["capabilities"]
        p_2d_stream["streaming"] = True
        p_3d_stream = dict(p_2d_stream, dimension="3d", rendering_pipeline="forward_plus")
        self.assertLess(vc.estimate_cost_pm(p_2d_stream), vc.estimate_cost_pm(p_3d_stream))

        p2 = _t3_rd_renderer_profile()
        p2["adrs"][0]["file"] = "../escape.md"
        self._assert_fails(p2, "path traversal")

        p3 = _t0_profile()
        p3["milestones"].append(copy.deepcopy(p3["milestones"][0]))
        self._assert_fails(p3, "duplicate milestone")

        p4 = _t3_rd_renderer_profile()
        self._assert_fails(
            p4,
            "exit ramp",
            adrs={"adrs/0001-rust-wgpu-stack.md": "# ADR-0001\n\n<!-- ## Exit Ramp -->\n\n## Exit Ramp\n\n"},
        )

        p5 = _t0_profile()
        p5["milestones"][0]["id"] = "M0\n"
        self._assert_fails(p5, "pattern")

        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), _t0_profile())
            text = (engine_dir / "profile.json").read_text(encoding="utf-8").replace("16.6", "NaN")
            (engine_dir / "profile.json").write_text(text, encoding="utf-8")
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("nan", proc.stdout.lower() + proc.stderr.lower())

    def test_ship_game_cost_gate_catches_short_solo_multiplayer_t2(self) -> None:
        p = _t0_profile()
        p["team"] = {"size": 1, "timeline_months": 6.0, "experience": "indie"}
        p["tier_anchor"] = "T2_modern_3d_aa"
        p["capabilities"].update({
            "dimension": "3d",
            "rendering_pipeline": "forward_plus",
            "pbr_materials": True,
            "physics": "3d_rigid",
            "networking": "client_server",
        })
        p["modules"][1]["owns_capabilities"].append("pbr_materials")
        p["modules"].append({"name": "net", "layer": 2, "depends_on": ["core"], "owns_capabilities": ["networking"], "hot_path": True})
        p["milestones"][1]["delivers_capabilities"].extend(["pbr_materials", "networking"])
        self._assert_fails(p, "50% of ship_game capacity")

    def test_rejects_missing_docs_and_adr_without_exit_ramp(self) -> None:
        self._assert_fails(_t0_profile(), "architecture.md", include_arch=False)
        self._assert_fails(_t0_profile(), "roadmap.md", include_roadmap=False)

        p = _t3_rd_renderer_profile()
        self._assert_fails(p, "0001-rust-wgpu-stack.md", adrs={})
        self._assert_fails(p, "exit ramp", adrs={"adrs/0001-rust-wgpu-stack.md": _make_adr_text("No ramp", exit_ramp=False)})

    def test_rejects_non_default_language_without_stack_adr(self) -> None:
        p = _t3_rd_renderer_profile()
        p["adrs"] = []
        self._assert_fails(p, "adr")

    def test_probe_host_json_shape(self) -> None:
        proc = self._run_validator(["--probe-host"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertIn("platform", payload)
        self.assertIn("arch", payload)
        self.assertIn("cpu_count", payload)
        self.assertIsInstance(payload["tools"], dict)
        self.assertIn("python", payload["tools"])
        for tool_info in payload["tools"].values():
            self.assertIsInstance(tool_info["found"], bool)
            self.assertIn("path", tool_info)
            self.assertIn("version", tool_info)

    def test_cross_skill_shader_none_and_bare_physx_pass(self) -> None:
        p_2d = _t0_profile()
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_2d)
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)

        # sdl_gpu with shader_language='none' MUST fail!
        p_bad_sdl = _t0_profile()
        p_bad_sdl["team"]["timeline_months"] = 2.0
        p_bad_sdl["stack"]["graphics_api"] = "sdl_gpu"
        self._assert_fails(p_bad_sdl, "sdl_gpu")

        # bare 'physx' succeeds cleanly at T2
        p_3d = _t0_profile()
        p_3d["team"] = {"size": 3, "timeline_months": 18.0, "experience": "veteran"}
        p_3d["tier_anchor"] = "T2_modern_3d_aa"
        p_3d["stack"]["graphics_api"] = "vulkan"
        p_3d["stack"]["shader_language"] = "slang"
        p_3d["stack"]["physics"] = "physx"
        p_3d["capabilities"].update({
            "dimension": "3d",
            "rendering_pipeline": "forward_plus",
            "physics": "3d_rigid",
            "world_scale": "chunked",
        })
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_3d)
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_domain_specialist_25d_rollback_l6_hygiene_gates_and_cost(self) -> None:
        # Valid 2.5d HD-2D profile with forward_plus + pbr + heightfield + taa passes
        p_hd2d = _t0_profile()
        p_hd2d["team"] = {"size": 4, "timeline_months": 18.0, "experience": "indie"}
        p_hd2d["tier_anchor"] = "T1_modern_2d"
        p_hd2d["stack"]["graphics_api"] = "sdl_gpu"
        p_hd2d["stack"]["shader_language"] = "slang"
        p_hd2d["stack"]["physics"] = "jolt"
        p_hd2d["capabilities"].update({
            "dimension": "2.5d",
            "rendering_pipeline": "forward_plus",
            "pbr_materials": True,
            "upscaling_seam": "taa",
            "physics": "3d_rigid",
            "water_terrain_seam": "heightfield",
            "threading": "worker_pool",
        })
        p_hd2d["modules"][1]["owns_capabilities"].extend(["pbr_materials", "upscaling_seam"])
        p_hd2d["modules"][3]["owns_capabilities"].append("water_terrain_seam")
        p_hd2d["milestones"][1]["delivers_capabilities"].extend(["pbr_materials", "upscaling_seam", "water_terrain_seam"])
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_hd2d)
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)

        # 2.5d sprite_batch + pbr_materials fails; 2.5d software rtgi fails without rendering ADR and passes WITH it
        p_bad_25d = copy.deepcopy(p_hd2d)
        p_bad_25d["capabilities"]["rendering_pipeline"] = "sprite_batch"
        self._assert_fails(p_bad_25d, "2.5d")

        p_rt_25d = copy.deepcopy(p_hd2d)
        p_rt_25d["capabilities"]["rtgi"] = "software"
        p_rt_25d["modules"][1]["owns_capabilities"].append("rtgi")
        p_rt_25d["milestones"][1]["delivers_capabilities"].append("rtgi")
        self._assert_fails(p_rt_25d, "rendering")
        p_rt_25d["adrs"] = [{"id": "ADR-0001", "file": "adrs/0001-25d-gi.md", "status": "accepted", "topic": "rendering"}]
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_rt_25d, adrs={"adrs/0001-25d-gi.md": _make_adr_text("2.5D Radiance Cascades")})
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)

        # Box2D 2d_rigid + bit_exact_rollback requires physics/architecture ADR
        p_rb_box = _t1_rollback_profile()
        p_rb_box["capabilities"]["physics"] = "2d_rigid"
        p_rb_box["stack"]["physics"] = "box2d"
        self._assert_fails(p_rb_box, "bit_exact_rollback")

        # Layer-6 -> Layer-6 editor module split passes alongside L6 -> L5
        p_l6 = _t3_studio_open_world_profile()
        p_l6["modules"].append({"name": "editor_ui", "layer": 6, "depends_on": ["editor_shell"], "owns_capabilities": [], "hot_path": False})
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_l6)
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)

        # No hot_path=true in L0..3 fails; overlapping delivers/non_goals fails; shell && chain fails; SDL2 fails without ADR
        p_nohot = _t0_profile()
        for m in p_nohot["modules"]:
            m["hot_path"] = False
        self._assert_fails(p_nohot, "hot_path = true")

        p_ov = _t0_profile()
        p_ov["milestones"][0]["non_goals"] = ["dimension"]
        self._assert_fails(p_ov, "overlaps")

        p_chain = _t0_profile()
        p_chain["milestones"][0]["headless_gates"] = ["cmake --build build && ctest --test-dir build"]
        self._assert_fails(p_chain, "runnable")

        p_sdl2 = _t0_profile()
        p_sdl2["team"]["timeline_months"] = 2.0
        p_sdl2["stack"]["windowing"] = "sdl2"
        self._assert_fails(p_sdl2, "sdl2")

        # Unrelated stack ADR (Rust) must NOT bypass legacy OpenGL check
        p_bleed = _t3_rd_renderer_profile()
        p_bleed["stack"]["graphics_api"] = "opengl"
        self._assert_fails(p_bleed, "legacy", adrs={"adrs/0001-rust-wgpu-stack.md": _make_adr_text("Rust wgpu stack")})

        # 3 indies / 22 months shipping full T3 open-world MUST push back via cost multiplier
        p_small_t3 = _t3_studio_open_world_profile()
        p_small_t3["team"] = {"size": 3, "timeline_months": 22.0, "experience": "indie"}
        self._assert_fails(p_small_t3, "50% of ship_game capacity")

        # Clean sweep checks: sdl_renderer+2d_lit fails, sdl_renderer+slang fails, 2.5d sprite_batch+taa fails,
        # 3d forward_plus+shader_language='none' fails, vulkan+agc console passes, vulkan-1.3 token & opengl4.6/box2d 2.4 work,
        # and 1e999 infinite number is rejected!
        p_r_2dlit = _t1_rollback_profile()
        p_r_2dlit["stack"]["graphics_api"] = "sdl_renderer"
        self._assert_fails(p_r_2dlit, "sdl_renderer")

        p_r_sh = _t0_profile()
        p_r_sh["stack"]["shader_language"] = "slang"
        self._assert_fails(p_r_sh, "shaderless")

        p_25d_taa = copy.deepcopy(p_hd2d)
        p_25d_taa["capabilities"]["rendering_pipeline"] = "sprite_batch"
        p_25d_taa["capabilities"]["pbr_materials"] = False
        p_25d_taa["capabilities"]["water_terrain_seam"] = "none"
        p_25d_taa["modules"][3]["owns_capabilities"] = []
        p_25d_taa["modules"][1]["owns_capabilities"] = ["dimension", "rendering_pipeline", "upscaling_seam"]
        p_25d_taa["milestones"][1]["delivers_capabilities"] = ["upscaling_seam"]
        self._assert_fails(p_25d_taa, "upscaling")

        p_3d_none = copy.deepcopy(p_hd2d)
        p_3d_none["capabilities"]["dimension"] = "3d"
        p_3d_none["stack"]["graphics_api"] = "vulkan"
        p_3d_none["stack"]["shader_language"] = "none"
        self._assert_fails(p_3d_none, "shader_language != 'none'")

        p_agc = _t3_studio_open_world_profile()
        p_agc["stack"]["graphics_api"] = "vulkan-1.3 + agc"
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_agc)
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)

        for slot, val in [("graphics_api", "opengl4.6"), ("physics", "box2d 2.4")]:
            p_l2 = _t0_profile()
            p_l2["team"]["timeline_months"] = 2.0
            p_l2["stack"][slot] = val
            self._assert_fails(p_l2, "legacy")

        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), _t0_profile())
            text = (engine_dir / "profile.json").read_text(encoding="utf-8").replace("16.6", "1e999")
            (engine_dir / "profile.json").write_text(text, encoding="utf-8")
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("finite", proc.stdout.lower() + proc.stderr.lower())

    def test_r4_coherence_shader_none_web_and_stack_mismatch(self) -> None:
        # sdl_renderer supports web platform; 2d rejects taa/heightfield; programmable GPUs reject shader_language='none'
        p_web_2d = _t0_profile()
        p_web_2d["target_platforms"] = ["windows", "web"]
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_web_2d)
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)

        p_vk_none = _t0_profile()
        p_vk_none["team"]["timeline_months"] = 2.0
        p_vk_none["stack"]["graphics_api"] = "vulkan"
        self._assert_fails(p_vk_none, "shader_language != 'none'")

        p_2d_taa = _t0_profile()
        p_2d_taa["capabilities"]["upscaling_seam"] = "taa"
        p_2d_taa["modules"][1]["owns_capabilities"].append("upscaling_seam")
        p_2d_taa["milestones"][1]["delivers_capabilities"].append("upscaling_seam")
        self._assert_fails(p_2d_taa, "upscaling_seam")

        p_2d_hf = _t0_profile()
        p_2d_hf["capabilities"]["water_terrain_seam"] = "heightfield"
        p_2d_hf["modules"][1]["owns_capabilities"].append("water_terrain_seam")
        p_2d_hf["milestones"][1]["delivers_capabilities"].append("water_terrain_seam")
        self._assert_fails(p_2d_hf, "water_terrain_seam")

        # DirectX 12 spaced normalization catches Linux incompatibility + wgpu on web blocks meshlets
        p_dx12_linux = _t3_studio_open_world_profile()
        p_dx12_linux["stack"]["graphics_api"] = "DirectX 12"
        p_dx12_linux["target_platforms"] = ["linux"]
        self._assert_fails(p_dx12_linux, "linux")

        p_wgpu_web = _t3_rd_renderer_profile()
        p_wgpu_web["target_platforms"] = ["windows", "web"]
        self._assert_fails(p_wgpu_web, "meshlets")

        # Stack vs capabilities mismatches and c_abi_external ownership < layer 5
        p_3d_box = _t3_studio_open_world_profile()
        p_3d_box["stack"]["physics"] = "box2d"
        self._assert_fails(p_3d_box, "2D physics library")

        p_cabi_imgui = _t3_studio_open_world_profile()
        p_cabi_imgui["stack"]["editor_strategy"] = "imgui"
        self._assert_fails(p_cabi_imgui, "imgui-only")

        p_cabi_owner = _t3_studio_open_world_profile()
        p_cabi_owner["modules"][-1]["owns_capabilities"] = []
        p_cabi_owner["modules"][-3]["owns_capabilities"] = ["editor"]
        self._assert_fails(p_cabi_owner, "layer >= 5")

        # Non-legacy rendering ADR, HTML-comment/Alternatives mentions MUST NOT bypass legacy checks
        p_25d_leg = _t0_profile()
        p_25d_leg["team"] = {"size": 2, "timeline_months": 12.0, "experience": "veteran"}
        p_25d_leg["stack"]["graphics_api"] = "opengl"
        p_25d_leg["stack"]["shader_language"] = "glsl"
        p_25d_leg["adrs"] = [{"id": "ADR-0001", "file": "adrs/0001-rad.md", "status": "accepted", "topic": "rendering"}]
        self._assert_fails(
            p_25d_leg,
            "legacy",
            adrs={"adrs/0001-rad.md": _make_adr_text("2.5D Radiance Cascades") + "\n<!-- glsl -->\n## Alternatives Considered\n- OpenGL: Rejected.\n"},
        )

        # Direct3D 11 triggers legacy check; box2d_v3 + 3d_rigid, physx5 + 2d_rigid, single_screen + streaming, sdl_gpu + visbuffer fail
        p_d3d11 = _t0_profile()
        p_d3d11["target_platforms"] = ["windows"]
        p_d3d11["stack"]["graphics_api"] = "Direct3D 11"
        p_d3d11["stack"]["shader_language"] = "hlsl"
        self._assert_fails(p_d3d11, "legacy")

        p_b2v3 = _t3_studio_open_world_profile()
        p_b2v3["stack"]["physics"] = "box2d_v3"
        self._assert_fails(p_b2v3, "2D physics library")

        p_px5 = _t1_rollback_profile()
        p_px5["capabilities"]["physics"] = "2d_rigid"
        p_px5["stack"]["physics"] = "physx5"
        self._assert_fails(p_px5, "physics library")

        p_ss = _t0_profile()
        p_ss["capabilities"]["world_scale"] = "single_screen"
        p_ss["capabilities"]["streaming"] = True
        p_ss["capabilities"]["threading"] = "worker_pool"
        p_ss["budgets"]["streaming_io_mb_s"] = 100
        self._assert_fails(p_ss, "single_screen")

        p_sg_vb = _t3_rd_renderer_profile()
        p_sg_vb["capabilities"]["meshlets"] = False
        p_sg_vb["stack"]["graphics_api"] = "sdl_gpu"
        self._assert_fails(p_sg_vb, "gpu_driven_visbuffer")

        import validate_contract as vc
        p_vk = _t1_rollback_profile()
        c1 = vc.estimate_cost_pm(p_vk["capabilities"], p_vk["stack"], ["windows"])
        s2 = dict(p_vk["stack"], graphics_api="opengl + vulkan")
        c2 = vc.estimate_cost_pm(p_vk["capabilities"], s2, ["windows"])
        self.assertEqual(round(c2 - c1, 2), 2.0)

        # R6 checks: family-specific legacy ADR, opengles+none, 2.5d+rtgi, wgsl/hlsl mismatch,
        # 2d_rigid+custom_aabb, aabb_grid+box2d, webgpu+sdl3+meshlets, T2 runtime_app+editor, quoted (), 1 error per check
        p_ogl_dx11 = _t0_profile()
        p_ogl_dx11["target_platforms"] = ["windows"]
        p_ogl_dx11["stack"]["graphics_api"] = "dx11"
        p_ogl_dx11["stack"]["shader_language"] = "hlsl"
        p_ogl_dx11["adrs"] = [{"id": "ADR-0001", "file": "adrs/0001-ogl.md", "status": "accepted", "topic": "rendering"}]
        self._assert_fails(p_ogl_dx11, "dx11", adrs={"adrs/0001-ogl.md": _make_adr_text("OpenGL compatibility")})

        p_gles_none = _t0_profile()
        p_gles_none["stack"]["graphics_api"] = "opengles"
        self._assert_fails(p_gles_none, "shader_language != 'none'")

        p_25_rt = _t1_rollback_profile()
        p_25_rt["capabilities"]["dimension"] = "2.5d"
        p_25_rt["capabilities"]["rtgi"] = "software"
        p_25_rt["modules"][1]["owns_capabilities"].append("rtgi")
        p_25_rt["milestones"][1]["delivers_capabilities"].append("rtgi")
        self._assert_fails(p_25_rt, "rtgi")

        p_wgsl_bad = _t1_rollback_profile()
        p_wgsl_bad["stack"]["shader_language"] = "wgsl"
        self._assert_fails(p_wgsl_bad, "wgsl")

        p_web_hlsl = _t3_rd_renderer_profile()
        p_web_hlsl["target_platforms"] = ["web"]
        p_web_hlsl["capabilities"]["meshlets"] = False
        p_web_hlsl["stack"]["graphics_api"] = "webgpu"
        p_web_hlsl["stack"]["shader_language"] = "hlsl"
        self._assert_fails(p_web_hlsl, "hlsl")

        p_2d_ca = _t1_rollback_profile()
        p_2d_ca["capabilities"]["physics"] = "2d_rigid"
        p_2d_ca["stack"]["physics"] = "custom_aabb"
        self._assert_fails(p_2d_ca, "physics")

        p_ag_bx = _t1_rollback_profile()
        p_ag_bx["stack"]["physics"] = "box2d"
        self._assert_fails(p_ag_bx, "rigid-body")

        p_wgpu_comp = _t3_rd_renderer_profile()
        p_wgpu_comp["stack"]["graphics_api"] = "webgpu + sdl3"
        self._assert_fails(p_wgpu_comp, "meshlets")

        p_t2_ed = _t3_studio_open_world_profile()
        p_t2_ed["tier_anchor"] = "T2_modern_3d_aa"
        p_t2_ed["capabilities"].update({
            "rendering_pipeline": "forward_plus", "meshlets": False, "virtual_shadow_maps": False,
            "rtgi": "none", "world_scale": "chunked", "streaming": False, "large_world_coords": False,
            "threading": "worker_pool", "editor": "embedded_debug_ui", "water_terrain_seam": "none", "networking": "none",
        })
        p_t2_ed["modules"] = [m for m in p_t2_ed["modules"] if m["layer"] <= 4]
        p_t2_ed["modules"][2]["owns_capabilities"] = ["pbr_materials", "upscaling_seam"]
        p_t2_ed["modules"][3]["owns_capabilities"] = ["world_scale"]
        p_t2_ed["modules"][4]["owns_capabilities"] = ["physics", "audio"]
        p_t2_ed["modules"][-1]["owns_capabilities"] = ["editor"]
        p_t2_ed["milestones"] = [{"id": "M0", "title": "All", "delivers_capabilities": ["dimension", "rendering_pipeline", "pbr_materials", "upscaling_seam", "world_scale", "threading", "determinism", "physics", "audio", "editor"], "headless_gates": ["ctest --output-on-failure"], "non_goals": []}]
        self._assert_fails(p_t2_ed, "editor_app")

        self.assertTrue(vc._is_runnable_gate('"C:\\Program Files (x86)\\Game\\smoke.exe" --headless'))

        p_dup = _t0_profile()
        p_dup["capabilities"]["world_scale"] = "single_screen"
        p_dup["capabilities"]["streaming"] = True
        p_dup["capabilities"]["threading"] = "worker_pool"
        p_dup["budgets"]["streaming_io_mb_s"] = 50
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_dup)
            proc = self._run_validator([str(engine_dir), "--json"])
            errs = json.loads(proc.stdout)["errors"]
            ss_errs = [e for e in errs if "single_screen" in e]
            self.assertEqual(len(ss_errs), 1, errs)

    def test_r7_underscore_tokens_gapi_capabilities_and_t2_editor_app(self) -> None:
        # 1. Underscore-versioned GAPI / shader / physics tokens must normalize & require ADRs
        p_gl = _t0_profile()
        p_gl["stack"]["graphics_api"] = "opengl_4_6"
        p_gl["stack"]["shader_language"] = "none"
        self._assert_fails(p_gl, "shader_language")
        self._assert_fails(p_gl, "accepted 'rendering'")

        p_vk = _t3_studio_open_world_profile()
        p_vk["stack"]["graphics_api"] = "vulkan_1_3"
        p_vk["stack"]["shader_language"] = "none"
        self._assert_fails(p_vk, "shader_language")

        for phys_str in ("box2d_2_4",):
            p_2d = _t1_rollback_profile()
            p_2d["capabilities"]["physics"] = "2d_rigid"
            p_2d["stack"]["physics"] = phys_str
            self._assert_fails(p_2d, "accepted 'physics'")

        for phys_str in ("physx_3_4", "bullet_3"):
            p_3d = _t3_studio_open_world_profile()
            p_3d["stack"]["physics"] = phys_str
            self._assert_fails(p_3d, "accepted 'physics'")

        p_glsl = _t1_rollback_profile()
        p_glsl["stack"]["shader_language"] = "glsl_450"
        self._assert_fails(p_glsl, "accepted 'rendering'")

        # 2. HLSL compatibility with composite WebGPU/Metal and wgpu + web
        for bad_gapi, plats in (
            ("webgpu + sdl3", ["windows"]),
            ("metal (apple)", ["macos"]),
            ("webgpu + metal", ["windows", "macos"]),
            ("wgpu", ["windows", "web"]),
        ):
            p_hl = _t3_rd_renderer_profile()
            p_hl["stack"]["graphics_api"] = bad_gapi
            p_hl["stack"]["shader_language"] = "hlsl"
            p_hl["target_platforms"] = plats
            p_hl["capabilities"].update({"meshlets": False, "virtual_shadow_maps": False, "rtgi": "none", "rendering_pipeline": "forward_plus"})
            self._assert_fails(p_hl, "hlsl")

        # 3. Unconfounded WebGL2, OpenGL, and vulkan + webgpu on web cannot claim meshlets / VisBuffer / HW RTGI
        p_wgl = _t3_rd_renderer_profile()
        p_wgl["stack"]["language"] = "c++23"
        p_wgl["stack"]["build_system"] = "cmake"
        p_wgl["stack"]["windowing"] = "sdl3"
        p_wgl["stack"]["graphics_api"] = "webgl2"
        p_wgl["stack"]["shader_language"] = "glsl"
        p_wgl["target_platforms"] = ["web"]
        p_wgl["adrs"] = [
            {"id": "ADR-0001", "topic": "rendering", "status": "accepted", "file": "adrs/0001-wgl.md"}
        ]
        self._assert_fails(p_wgl, "gpu_driven_visbuffer", adrs={"adrs/0001-wgl.md": "# ADR 1\n\nUse WebGL2 with GLSL shaders.\n\n## Exit Ramp\nMigrate to WebGPU in M3 once targets settle.\n"})

        p_ogl_m = _t3_rd_renderer_profile()
        p_ogl_m["stack"]["language"] = "c++23"
        p_ogl_m["stack"]["build_system"] = "cmake"
        p_ogl_m["stack"]["windowing"] = "sdl3"
        p_ogl_m["stack"]["graphics_api"] = "opengl"
        p_ogl_m["capabilities"].update({"rtgi": "none", "rendering_pipeline": "gpu_driven_visbuffer", "meshlets": False})
        p_ogl_m["adrs"] = [
            {"id": "ADR-0001", "topic": "rendering", "status": "accepted", "file": "adrs/0001-gl.md"}
        ]
        self._assert_fails(p_ogl_m, "gpu_driven_visbuffer", adrs={"adrs/0001-gl.md": "# ADR 1\n\nUse OpenGL 4.6 fallback.\n\n## Exit Ramp\nMigrate to Vulkan 1.3 before beta milestone.\n"})

        p_vk_web = _t3_rd_renderer_profile()
        p_vk_web["stack"]["graphics_api"] = "vulkan + webgpu"
        p_vk_web["target_platforms"] = ["windows", "web"]
        self._assert_fails(p_vk_web, "gpu_driven_visbuffer")

        # 4. T2 embedded_debug_ui owned by Layer-4 game_app must fail; editor_app passes
        p_t2_game = _t3_studio_open_world_profile()
        p_t2_game["tier_anchor"] = "T2_modern_3d_aa"
        p_t2_game["capabilities"].update({
            "rendering_pipeline": "forward_plus", "meshlets": False, "virtual_shadow_maps": False,
            "rtgi": "none", "world_scale": "chunked", "streaming": False, "large_world_coords": False,
            "threading": "worker_pool", "editor": "embedded_debug_ui", "water_terrain_seam": "none", "networking": "none",
        })
        p_t2_game["modules"] = [m for m in p_t2_game["modules"] if m["layer"] <= 4]
        p_t2_game["modules"][2]["owns_capabilities"] = ["pbr_materials", "upscaling_seam"]
        p_t2_game["modules"][3]["owns_capabilities"] = ["world_scale"]
        p_t2_game["modules"][4]["owns_capabilities"] = ["physics", "audio"]
        p_t2_game["modules"][-1] = {
            "name": "game_app", "layer": 4,
            "depends_on": [m["name"] for m in p_t2_game["modules"][:-1]],
            "owns_capabilities": ["editor"], "hot_path": False,
        }
        p_t2_game["milestones"] = [{"id": "M0", "title": "All", "delivers_capabilities": ["dimension", "rendering_pipeline", "pbr_materials", "upscaling_seam", "world_scale", "threading", "determinism", "physics", "audio", "editor"], "headless_gates": ["ctest --output-on-failure"], "non_goals": []}]
        self._assert_fails(p_t2_game, "editor_app")

        p_t2_game["modules"][-1]["name"] = "EditorApp"
        with tempfile.TemporaryDirectory() as tmp:
            engine_dir = _write_contract(Path(tmp), p_t2_game)
            proc = self._run_validator([str(engine_dir), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        # R8 polish: editor_app at layer 5 fails, runtime_app -> editor_app fails, dx11_1 needs ADR
        p_t2_l5 = json.loads(json.dumps(p_t2_game))
        p_t2_l5["modules"][-1]["layer"] = 5
        self._assert_fails(p_t2_l5, "Layer-4 'editor_app'")

        p_rt_dep = json.loads(json.dumps(p_t2_game))
        p_rt_dep["modules"][-1]["name"] = "editor_app"
        p_rt_dep["modules"].append({
            "name": "runtime_app", "layer": 4,
            "depends_on": ["editor_app"],
            "owns_capabilities": [], "hot_path": False,
        })
        self._assert_fails(p_rt_dep, "cannot depend on 'editor_app'")

        p_dx11 = _t1_rollback_profile()
        p_dx11["stack"]["graphics_api"] = "dx11_1"
        self._assert_fails(p_dx11, "accepted 'rendering'")


if __name__ == "__main__":
    unittest.main()
