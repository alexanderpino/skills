#!/usr/bin/env python3
"""unittest suite for engine-builder/scripts/builder_ctl.py.

Git-touching tests run against real temporary repositories (git init, local user.name/user.email,
local core.hooksPath so the machine's global hooks cannot interfere).
Run from the skill root: python3 -m unittest discover -s scripts/tests -v
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "builder_ctl.py"
SKILL_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_BRIEF = SKILL_ROOT / "assets" / "templates" / "asset-request-brief.example.json"
# Present only when engine-architect is installed next to this skill; the test that uses them skips otherwise.
M0_SKELETON = SKILL_ROOT.parent / "engine-architect" / "assets" / "m0_skeleton"
M0_GENERATOR = M0_SKELETON / "tools" / "asset-pipeline" / "procedural_assets.py"
M0_LINT = M0_SKELETON / "tools" / "validators" / "asset_lint.py"
_spec = importlib.util.spec_from_file_location("builder_ctl", SCRIPT)
bc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bc)

FIXED_NOW = "2026-12-11T12:00:00Z"
FRESH_PROBE = "2026-12-11T06:00:00Z"
STALE_PROBE = "2026-12-09T11:00:00Z"
CHECKPOINT = "production/session-state/active.md"
BASE_GATES = ["configure", "build", "unit"]


# ----------------------------------------------------------------------------------------------
# Fixture builders
# ----------------------------------------------------------------------------------------------

def make_milestone(mid, deps, status="pending", gates=None, bps=None, caps=None, title=None):
    return {
        "id": mid, "title": title or f"Milestone {mid}", "goal": f"goal of {mid}", "status": status,
        "owner_skill": "engine-builder", "depends_on": deps, "required_blueprints": bps or [],
        "required_capabilities": caps or [], "deliverables": [f"deliverable of {mid}"],
        "gates": gates or list(BASE_GATES), "headless_check_cmd": f"python3 scripts/verify.py --milestone {mid}",
        "attempts": 0, "max_attempts": 3, "base_commit": None, "fallback_option": f"simpler rung for {mid}",
        "fallback_history": [], "evidence": None,
    }


def make_evidence(gates=None, commit="abc1234", tests_failed=0, gpu=0, san=0):
    return {"commit": commit, "utc": FIXED_NOW, "tests_passed": 12, "tests_failed": tests_failed,
            "gpu_validation_errors": gpu, "sanitizer_errors": san, "gates_passed": gates or list(BASE_GATES)}


def make_milestones(name="Forge"):
    m0 = make_milestone("M0", [], status="done", bps=["verification-profiling-and-ci"])
    m0["evidence"] = make_evidence()
    m1 = make_milestone("M1", ["M0"], bps=["core-memory-and-cpp23", "jobs-and-threading"], caps=["material_pbr"],
                        title="Memory tiers")
    m2 = make_milestone("M2", ["M1"], bps=["world-ecs-and-lwc"])
    mf = make_milestone("M_FINAL", ["M2"], gates=BASE_GATES + ["replay"], bps=["gameplay-scripting-and-editor"])
    return {"schema_version": 1, "engine_name": name, "milestones": [m0, m1, m2, mf]}


def make_profile(name="Forge"):
    choice = {"choice": "default", "adr": "ADR-0001", "fallback": "simpler"}
    subsystems = {k: dict(choice) for k in ["platform_layer", "gpu_api", "shader_pipeline", "ecs", "physics",
                                             "navigation", "animation", "audio", "ui", "networking", "scripting",
                                             "asset_pipeline", "package_manager", "test_framework"]}
    return {
        "schema_version": 1, "engine_name": name, "origin": "greenfield", "mode": "autonomous",
        "prompt": "a 3d action adventure", "genre": "3d_action_adventure", "scale_tier": "tier2_aa",
        "dimensionality": "3d", "world_scale": "bounded_fp32", "xr_mode": "none", "xr_targets": [],
        "target_platforms": ["linux_x64"], "verification_backends": ["null", "cpu_reference"],
        "performance": {"target_fps": 60, "frame_budget_ms": 16.67, "sim_tick_hz": 60,
                        "max_input_latency_ms": 50, "memory_budget_mb": 2048},
        "determinism": "replay_same_binary", "subsystems": subsystems,
        "vertical_slice": {"name": "slice", "description": "walk and jump", "scenario_steps": ["spawn"],
                           "acceptance": [{"metric": "p99_frame_ms", "comparator": "<=", "value": 16.67,
                                           "unit": "ms"}],
                           "assets_required": ["material_pbr"]},
        "scope_assessment": {"verdict": "proceed", "rationale": ["fits the team"]},
        "created_utc": FIXED_NOW, "updated_utc": FIXED_NOW,
    }


def make_capabilities(probed=FRESH_PROBE):
    tool = {"path": "/usr/bin/x", "version": "3.30", "meets_min": True}
    return {
        "schema_version": 1, "probed_utc": probed,
        "os": {"name": "linux", "version": "6", "arch": "x86_64"},
        "cpu": {"logical_cores": 8, "cache_line_bytes": 64, "cache_line_source": "sysfs", "simd": ["avx2"]},
        "compilers": [], "build_tools": {"cmake": tool, "ninja": tool}, "shader_tools": [], "package_managers": [],
        "gpu": {"devices": [], "software_rasterizers": ["lavapipe"], "vulkan_validation_layer": True,
                "moltenvk": False},
        "xr": {"openxr_runtime": None, "headless_capable": False},
        "sanitizers": {"asan": True, "ubsan": True, "tsan": True, "msan": False},
        "tools": {"git": True, "python": "3.12", "flip_cli": False},
        "verification_backends": ["null", "cpu_reference"],
    }


def binding(pid, kind, priority, verified=False, formats=None, locator=None):
    return {"provider_id": pid, "kind": kind, "locator": locator or f"loc/{pid}", "priority": priority,
            "formats_out": formats or ["openpbr_json", "png"], "verified": verified, "evidence": "fixture"}


def fallback(role):
    fmt = {"mesh_3d": ["glb"], "skeletal_anim_3d": ["glb"], "texture_paint_3d": ["png"],
           "material_pbr": ["openpbr_json"], "sprite_2d": ["png", "atlas_json"], "audio_sfx": ["wav"],
           "terrain_world": ["heightfield_exr"], "pbr_math": ["reference_formula"]}[role]
    return binding(f"procedural:{role}", "procedural_fallback", 0, formats=fmt,
                   locator="tools/asset-pipeline/procedural_assets.py")


def make_providers():
    roles = {role: {"bindings": [fallback(role)]} for role in bc.ROLES}
    roles["material_pbr"]["bindings"] = [
        binding("skill:pbr-a", "sibling_skill", 80, verified=False, formats=["openpbr_json", "mtlx"]),
        binding("mcp:pbr-b", "mcp_tool", 80, verified=True, formats=["openpbr_json", "mtlx"]),
        binding("cli:texgen", "cli", 60, formats=["png", "exr"], locator="tools/texgen"),
        fallback("material_pbr"),
    ]
    roles["mesh_3d"]["bindings"] = [
        binding("role:technical-artist", "agent_role", 50, formats=["glb"], locator="technical-artist"),
        fallback("mesh_3d"),
    ]
    return {"schema_version": 1, "discovered_utc": FIXED_NOW,
            "sources_scanned": {"skills_dirs": [], "mcp_manifest": None, "cli_candidates": None}, "roles": roles}


def make_conventions(commit_policy="auto", checkpoint=CHECKPOINT):
    bindings = {bp: None for bp in bc.BLUEPRINTS}
    bindings["core-memory-and-cpp23"] = "engine-programmer"
    return {
        "schema_version": 1, "discovered_utc": FIXED_NOW, "framework_detected": True,
        "instruction_files": ["CLAUDE.md"],
        "config": {"file": "project.yaml", "engine_name": "Forge", "code_root": "engine", "test_root": "tests",
                   "build_cmd": None, "test_cmd": None, "adr_dir": "docs/adr", "adr_glob": "ADR-*.md",
                   "automation_mode": "autonomous" if commit_policy == "auto" else "guided",
                   "performance": {}, "platforms": []},
        "policies": {"write_policy": "auto", "commit_policy": commit_policy, "rollback_strategy": "stash_then_reset",
                     "change_process": {"kind": "none", "path": None}, "session_checkpoint": checkpoint,
                     "never_bypass_hooks": True},
        "roles": [
            {"name": "engine-programmer", "file": ".claude/agents/engine-programmer.md",
             "description": "core engine systems", "domains": ["core-memory-and-cpp23"]},
            {"name": "qa-lead", "file": ".claude/agents/qa-lead.md", "description": "tests", "domains": ["qa"]},
        ],
        "role_bindings": bindings,
        "review_roles": {"architecture": None, "qa": "qa-lead", "security": None, "performance": None},
        "rules": [
            {"file": ".claude/rules/engine-code.md", "paths": ["engine/**"]},
            {"file": ".claude/rules/gameplay.md", "paths": ["src/gameplay/**"]},
            {"file": ".claude/rules/jobs.md", "paths": ["engine/jobs/**/*.{h,cpp}"]},
            {"file": ".claude/rules/tests.md", "paths": ["tests/**/*.cpp"]},
        ],
        "process_skills": [],
        "definition_of_done": {"file": "CLAUDE.md", "heading": "Definition of Done"},
    }


def wjson(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def rjson(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def run_git(root: Path, *args, check=True) -> str:
    proc = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise AssertionError(f"git {args} failed: {proc.stderr}")
    return proc.stdout


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = bc.main([str(a) for a in argv])
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class EngineCase(unittest.TestCase):
    """Fixture: a target engine repository with a complete .engine/ contract."""

    git_repo = False
    commit_policy = "auto"
    subdir = ""

    def setUp(self):
        self._env = mock_env({"BUILDER_CTL_FIXED_UTC": FIXED_NOW})
        self._env.__enter__()
        self.tmp = Path(tempfile.mkdtemp(prefix="builder_ctl_"))
        self.top = self.tmp / "repo"
        self.root = self.top / self.subdir if self.subdir else self.top
        self.eng = self.root / ".engine"
        wjson(self.eng / "profile.json", make_profile())
        wjson(self.eng / "milestones.json", make_milestones())
        wjson(self.eng / "host-capabilities.json", make_capabilities())
        wjson(self.eng / "content-providers.json", make_providers())
        wjson(self.eng / "host-conventions.json", make_conventions(self.commit_policy))
        (self.root / CHECKPOINT).parent.mkdir(parents=True, exist_ok=True)
        (self.root / CHECKPOINT).write_text("# Session state\n", encoding="utf-8")
        if self.git_repo:
            self.init_git()

    def tearDown(self):
        self._env.__exit__(None, None, None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def init_git(self):
        self.hooks = self.tmp / "hooks"
        self.hooks.mkdir()
        self.top.mkdir(parents=True, exist_ok=True)
        run_git(self.top, "init", "-q")
        run_git(self.root, "config", "user.name", "Builder Test")
        run_git(self.root, "config", "user.email", "builder-test@example.invalid")
        run_git(self.root, "config", "commit.gpgsign", "false")
        run_git(self.root, "config", "core.hooksPath", str(self.hooks))
        (self.root / "engine" / "core").mkdir(parents=True)
        (self.root / "engine" / "core" / "alloc.cpp").write_text("int alloc() { return 1; }\n", encoding="utf-8")
        (self.root / ".gitignore").write_text("build/\n", encoding="utf-8")
        run_git(self.root, "add", "-A")
        run_git(self.root, "commit", "-q", "-m", "M0 state")

    def ms(self, mid=None):
        doc = rjson(self.eng / "milestones.json")
        if mid is None:
            return doc
        return next(m for m in doc["milestones"] if m["id"] == mid)

    def set_ms(self, mutate):
        doc = rjson(self.eng / "milestones.json")
        mutate(doc)
        wjson(self.eng / "milestones.json", doc)

    def head(self):
        return run_git(self.root, "rev-parse", "HEAD").strip()

    def short_head(self):
        return run_git(self.root, "rev-parse", "--short", "HEAD").strip()

    def fresh_evidence(self, **kwargs):
        """Evidence as scripts/verify.py writes it for the current HEAD."""
        return make_evidence(commit=self.short_head(), **kwargs)

    def subjects(self, n=5):
        return run_git(self.root, "log", f"-{n}", "--format=%s").splitlines()

    def call(self, *argv):
        return cli(argv[0], "--root", self.root, *argv[1:])

    def call_json(self, *argv):
        code, out, err = self.call(*argv)
        return code, (json.loads(out) if out.strip() else None), err


@contextlib.contextmanager
def _env_patch(values):
    old = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def mock_env(values):
    return _env_patch(values)


# ----------------------------------------------------------------------------------------------
# Validator and contract checks
# ----------------------------------------------------------------------------------------------

class ValidatorTests(EngineCase):
    def test_all_six_schemas_load_with_restricted_validator(self):
        for kind in bc.SCHEMA_FILES:
            self.assertIsInstance(bc.load_schema(kind), dict)
        self.assertEqual(bc.SCHEMA_DIR, SKILL_ROOT / "assets" / "schemas")

    def test_validator_reports_type_enum_pattern_and_ref_errors(self):
        doc = make_milestones()
        doc["milestones"][1]["status"] = "finished"
        doc["milestones"][1]["id"] = "X1"
        doc["milestones"][1]["attempts"] = "1"
        errs = bc.schema_errors("milestones", doc)
        text = "\n".join(errs)
        self.assertIn("finished", text)
        self.assertIn("does not match pattern", text)
        self.assertIn("expected type integer", text)

    def test_unsupported_schema_keyword_is_rejected(self):
        with self.assertRaises(bc.SchemaError):
            bc.check_schema({"type": "object", "oneOf": []})

    def test_validate_ok_on_fixture(self):
        code, data, _ = self.call_json("validate")
        self.assertEqual(code, 0, data)
        self.assertTrue(data["ok"])

    def test_validate_detects_cycle_and_unknown_dependency(self):
        def mutate(doc):
            doc["milestones"][1]["depends_on"] = ["M0", "M2"]
            doc["milestones"][2]["depends_on"] = ["M1", "M9"]
        self.set_ms(mutate)
        code, data, _ = self.call_json("validate")
        self.assertEqual(code, 1)
        text = "\n".join(data["errors"])
        self.assertIn("dependency cycle", text)
        self.assertIn("unknown M9", text)

    def test_validate_m0_first_and_m_final_last(self):
        def mutate(doc):
            ms = doc["milestones"]
            doc["milestones"] = [ms[1], ms[0], ms[3], ms[2]]
        self.set_ms(mutate)
        code, data, _ = self.call_json("validate")
        self.assertEqual(code, 1)
        text = "\n".join(data["errors"])
        self.assertIn("M0 must be the first", text)
        self.assertIn("M_FINAL must be last", text)

    def test_validate_provider_role_must_end_in_procedural_fallback(self):
        doc = make_providers()
        doc["roles"]["audio_sfx"]["bindings"] = [binding("cli:sfx", "cli", 60, formats=["wav"])]
        wjson(self.eng / "content-providers.json", doc)
        code, data, _ = self.call_json("validate")
        self.assertEqual(code, 1)
        self.assertTrue(any("audio_sfx does not end in a procedural_fallback" in e for e in data["errors"]))

    def test_validate_engine_name_mismatch(self):
        wjson(self.eng / "milestones.json", make_milestones(name="Other"))
        code, data, _ = self.call_json("validate")
        self.assertEqual(code, 1)
        self.assertIn("semantic: profile.engine_name != milestones.engine_name", data["errors"])

    def test_validate_checks_evidence_and_brief_files(self):
        wjson(self.eng / "evidence" / "M1.json", dict(make_evidence(), tests_failed=-1))
        wjson(self.eng / "briefs" / "AB-0001.json", {"schema_version": 1})
        code, data, _ = self.call_json("validate")
        self.assertEqual(code, 1)
        text = "\n".join(data["errors"])
        self.assertIn("evidence/M1.json", text)
        self.assertIn("briefs/AB-0001.json", text)

    def test_validate_skips_round_files_and_checks_target_suffix(self):
        brief = rjson(EXAMPLE_BRIEF)
        wjson(self.eng / "briefs" / "AB-0001.json", brief)
        wjson(self.eng / "briefs" / "AB-0001.round1.json", {"files_checked": 1, "errors": 1, "diagnostics": []})
        code, data, _ = self.call_json("validate")
        self.assertFalse(any("round1" in e for e in data.get("errors", [])), data)
        wjson(self.eng / "briefs" / "AB-0002.json", dict(brief, brief_id="AB-0002", target_path="assets/raw/mat.json"))
        code, data, _ = self.call_json("validate")
        self.assertEqual(code, 1)
        self.assertTrue(any("briefs/AB-0002.json: target_path must end in .openpbr.json" in e
                            for e in data["errors"]), data["errors"])

    def test_validate_missing_engine_dir_is_usage_error(self):
        code, _, err = cli("validate", "--root", self.tmp / "nowhere")
        self.assertEqual(code, 2)
        self.assertIn("engine-architect", err)


# ----------------------------------------------------------------------------------------------
# status / next
# ----------------------------------------------------------------------------------------------

class NextTests(EngineCase):
    def test_status_prints_table_and_next(self):
        code, out, _ = self.call("status")
        self.assertEqual(code, 0)
        self.assertIn("engine: Forge", out)
        self.assertRegex(out, r"M1\s+pending\s+0/3\s+configure,build,unit\s+Memory tiers")
        self.assertIn("next: M1 (Memory tiers)", out)

    def test_next_returns_first_ready_milestone_in_dependency_order(self):
        code, data, _ = self.call_json("next")
        self.assertEqual(code, 0)
        self.assertEqual(data["milestone"], "M1")
        self.assertEqual(data["gates"], BASE_GATES)
        self.assertEqual(data["headless_check_cmd"], "python3 scripts/verify.py --milestone M1")
        self.set_ms(lambda d: d["milestones"][1].update(status="done", evidence=make_evidence()))
        code, data, _ = self.call_json("next")
        self.assertEqual(data["milestone"], "M2")

    def test_next_prefers_milestone_already_in_progress(self):
        def mutate(doc):
            doc["milestones"][1].update(status="done", evidence=make_evidence())
            doc["milestones"][2]["depends_on"] = ["M0"]
            doc["milestones"][3]["depends_on"] = ["M1", "M2"]
            doc["milestones"][2]["status"] = "in_progress"
        self.set_ms(mutate)
        code, data, _ = self.call_json("next")
        self.assertEqual((code, data["milestone"]), (0, "M2"))

    def test_next_blocked_detection_exits_1_and_names_blockers(self):
        self.set_ms(lambda d: d["milestones"][1].update(status="escalated", attempts=3))
        code, data, err = self.call_json("next")
        self.assertEqual(code, 1)
        self.assertIsNone(data["milestone"])
        self.assertEqual(data["blocked"], ["M1"])
        self.assertEqual(data["waiting"], {"M2": ["M1 (escalated)"], "M_FINAL": ["M2 (pending)"]})
        self.assertIn("stuck: M1", err)

    def test_next_all_done_exits_0(self):
        self.set_ms(lambda d: [m.update(status="done", evidence=make_evidence()) for m in d["milestones"]])
        code, data, _ = self.call_json("next")
        self.assertEqual(code, 0)
        self.assertTrue(data["all_done"])

    def test_next_blueprint_paths_are_absolute_and_module_paths_from_table(self):
        _, data, _ = self.call_json("next")
        self.assertEqual(data["blueprints"], [
            str(SKILL_ROOT / "references" / "blueprints" / "core-memory-and-cpp23.md"),
            str(SKILL_ROOT / "references" / "blueprints" / "jobs-and-threading.md")])
        self.assertTrue(all(Path(p).is_absolute() for p in data["blueprints"]))
        self.assertEqual(data["module_paths"], {"core-memory-and-cpp23": ["engine/core/", "engine/memory/"],
                                                "jobs-and-threading": ["engine/jobs/"]})

    def test_next_capability_binding_highest_priority_verified_wins_tie(self):
        _, data, _ = self.call_json("next")
        self.assertEqual(data["capabilities"]["material_pbr"]["provider_id"], "mcp:pbr-b")

    def test_next_role_delegation_review_roles_dod_and_policies(self):
        _, data, _ = self.call_json("next")
        self.assertEqual(data["delegate_roles"], {"core-memory-and-cpp23": "engine-programmer",
                                                  "jobs-and-threading": None})
        self.assertEqual(data["review_roles"]["qa"], "qa-lead")
        self.assertEqual(data["definition_of_done"], {"file": "CLAUDE.md", "heading": "Definition of Done"})
        self.assertEqual(data["policies"]["commit_policy"], "auto")
        self.assertEqual(data["policies"]["session_checkpoint"], CHECKPOINT)

    def test_next_applicable_rules_match_module_paths(self):
        _, data, _ = self.call_json("next")
        self.assertEqual(data["applicable_rules"], [".claude/rules/engine-code.md", ".claude/rules/jobs.md"])

    def test_next_without_host_conventions_uses_defaults(self):
        (self.eng / "host-conventions.json").unlink()
        code, data, _ = self.call_json("next")
        self.assertEqual(code, 0)
        self.assertEqual(data["policies"]["commit_policy"], "auto")
        self.assertEqual(data["delegate_roles"], {"core-memory-and-cpp23": None, "jobs-and-threading": None})
        self.assertEqual(data["applicable_rules"], [])

    def test_rule_glob_matching(self):
        match = bc.glob_matches_module
        self.assertTrue(match("engine/**", "engine/core/"))
        self.assertTrue(match("**/*.cpp", "engine/core/"))
        self.assertTrue(match("engine/*/include/**", "engine/core/"))
        self.assertTrue(match("engine/jobs/**/*.{h,cpp}", "engine/jobs/"))
        self.assertTrue(match("tests/**/*.cpp", "tests/"))
        self.assertTrue(match("engine/", "engine/renderer/features/"))
        self.assertTrue(match("engine", "engine/core/"))
        self.assertTrue(match("./game/src/**", "game/src/"))
        self.assertFalse(match("src/gameplay/**", "engine/core/"))
        self.assertFalse(match("engine/render*/**", "engine/core/"))
        self.assertFalse(match("engine/*.h", "engine/core/"))
        self.assertFalse(match("tools/validators/**", "tools/asset-pipeline/"))


# ----------------------------------------------------------------------------------------------
# preflight / start
# ----------------------------------------------------------------------------------------------

class PreflightTests(EngineCase):
    git_repo = True

    def test_preflight_ok_prints_policies(self):
        code, data, _ = self.call_json("preflight")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["policies"]["commit_policy"], "auto")
        self.assertEqual(data["probe_age_hours"], 6.0)

    def test_preflight_stale_probe(self):
        wjson(self.eng / "host-capabilities.json", make_capabilities(STALE_PROBE))
        code, data, err = self.call_json("preflight")
        self.assertEqual(code, 1)
        self.assertIn("run engine-architect probe-host", err)
        self.assertTrue(any("49.0 h old" in e for e in data["errors"]))

    def test_preflight_missing_probe(self):
        (self.eng / "host-capabilities.json").unlink()
        code, data, _ = self.call_json("preflight")
        self.assertEqual(code, 1)
        self.assertTrue(any("probe-host" in e for e in data["errors"]))

    def test_preflight_dirty_tree_lists_files_but_ignores_engine_dir(self):
        (self.eng / "progress.md").write_text("# log\n", encoding="utf-8")
        (self.root / CHECKPOINT).write_text("# Session state\n- line\n", encoding="utf-8")
        code, data, _ = self.call_json("preflight")
        self.assertEqual(code, 0, data)
        (self.root / "engine" / "core" / "alloc.cpp").write_text("int alloc() { return 2; }\n", encoding="utf-8")
        (self.root / "notes.txt").write_text("x\n", encoding="utf-8")
        (self.root / "build").mkdir()
        (self.root / "build" / "ignored.o").write_text("obj\n", encoding="utf-8")
        code, data, _ = self.call_json("preflight")
        self.assertEqual(code, 1)
        self.assertEqual(data["dirty_files"], ["engine/core/alloc.cpp", "notes.txt"])

    def test_preflight_outside_git_fails(self):
        shutil.rmtree(self.root / ".git")
        code, data, _ = self.call_json("preflight")
        self.assertEqual(code, 1)
        self.assertTrue(any("not inside a git work tree" in e for e in data["errors"]))


class StartTests(EngineCase):
    git_repo = True

    def test_start_sets_base_commit_progress_and_checkpoint(self):
        head = self.head()
        code, data, _ = self.call_json("start", "--milestone", "M1")
        self.assertEqual(code, 0)
        m1 = self.ms("M1")
        self.assertEqual((m1["status"], m1["base_commit"]), ("in_progress", head))
        self.assertIn(f"## {FIXED_NOW} engine-builder M1 start", (self.eng / "progress.md").read_text())
        cp = (self.root / CHECKPOINT).read_text()
        self.assertEqual(cp.count("engine-builder M1 start"), 1)
        self.assertEqual(data["checkpoint"], CHECKPOINT)

    def test_start_is_idempotent_for_in_progress(self):
        self.call("start", "--milestone", "M1")
        base = self.ms("M1")["base_commit"]
        code, data, _ = self.call_json("start", "--milestone", "M1")
        self.assertEqual(code, 0)
        self.assertTrue(data["resumed"])
        self.assertEqual(self.ms("M1")["base_commit"], base)

    def test_start_rejects_unready_milestone(self):
        code, _, err = self.call("start", "--milestone", "M2")
        self.assertEqual(code, 1)
        self.assertIn("depends on M1 (pending)", err)
        self.assertEqual(self.ms("M2")["status"], "pending")

    def test_start_rejects_dirty_tree(self):
        (self.root / "stray.cpp").write_text("int x;\n", encoding="utf-8")
        code, data, _ = self.call_json("start", "--milestone", "M1")
        self.assertEqual(code, 1)
        self.assertEqual(data["dirty_files"], ["stray.cpp"])
        self.assertEqual(self.ms("M1")["status"], "pending")


# ----------------------------------------------------------------------------------------------
# record-pass
# ----------------------------------------------------------------------------------------------

class RecordPassTests(EngineCase):
    git_repo = True

    def begin(self, evidence=None):
        self.assertEqual(self.call("start", "--milestone", "M1")[0], 0)
        (self.root / "engine" / "core" / "tlsf.cpp").write_text("int tlsf() { return 0; }\n", encoding="utf-8")
        wjson(self.eng / "evidence" / "M1.json", evidence or self.fresh_evidence())

    def test_record_pass_auto_commits_work_then_state(self):
        self.begin()
        code, data, _ = self.call_json("record-pass", "--milestone", "M1", "--message", "TLSF allocator")
        self.assertEqual(code, 0, data)
        self.assertEqual(self.subjects(3), ["engine-state: M1 done", "M1: Memory tiers (engine-builder)",
                                             "M0 state"])
        work_sha = run_git(self.root, "rev-parse", "--short", "HEAD~1").strip()
        m1 = self.ms("M1")
        self.assertEqual(m1["status"], "done")
        self.assertEqual(m1["evidence"]["commit"], work_sha)
        self.assertEqual(data["commit"], work_sha)
        self.assertIn("TLSF allocator", run_git(self.root, "log", "-1", "--format=%b", "HEAD~1"))
        self.assertIn("engine/core/tlsf.cpp", run_git(self.root, "show", "--name-only", "--format=", "HEAD~1"))
        self.assertEqual(run_git(self.root, "status", "--porcelain"), "")
        self.assertIn("engine-builder M1 done", (self.root / CHECKPOINT).read_text())

    def test_record_pass_ask_policy_without_approval_changes_nothing(self):
        wjson(self.eng / "host-conventions.json", make_conventions("ask"))
        run_git(self.root, "commit", "-q", "-am", "ask policy")
        self.begin()
        before = (self.eng / "milestones.json").read_bytes()
        progress = (self.eng / "progress.md").read_bytes()
        head = self.head()
        code, _, err = self.call("record-pass", "--milestone", "M1")
        self.assertEqual(code, 1)
        self.assertIn("commit approval required", err)
        self.assertEqual((self.eng / "milestones.json").read_bytes(), before)
        self.assertEqual((self.eng / "progress.md").read_bytes(), progress)
        self.assertEqual(self.head(), head)

    def test_record_pass_ask_policy_with_approval_commits(self):
        wjson(self.eng / "host-conventions.json", make_conventions("ask"))
        run_git(self.root, "commit", "-q", "-am", "ask policy")
        self.begin()
        code, data, _ = self.call_json("record-pass", "--milestone", "M1", "--commit-approved")
        self.assertEqual(code, 0)
        self.assertEqual(data["commit_policy"], "ask")
        self.assertEqual(self.subjects(2), ["engine-state: M1 done", "M1: Memory tiers (engine-builder)"])

    def _assert_rejected(self, evidence, needle):
        self.begin(evidence)
        head = self.head()
        code, data, _ = self.call_json("record-pass", "--milestone", "M1")
        self.assertEqual(code, 1)
        self.assertIn(needle, json.dumps(data))
        self.assertEqual(self.ms("M1")["status"], "in_progress")
        self.assertEqual(self.head(), head)

    def test_record_pass_rejects_missing_gate(self):
        self._assert_rejected(self.fresh_evidence(gates=["configure", "build"]), "gate unit not passed")

    def test_record_pass_rejects_gpu_validation_errors(self):
        self._assert_rejected(self.fresh_evidence(gpu=2), "gpu_validation_errors = 2")

    def test_record_pass_rejects_sanitizer_errors(self):
        self._assert_rejected(self.fresh_evidence(san=1), "sanitizer_errors = 1")

    def test_record_pass_rejects_failing_tests(self):
        self._assert_rejected(self.fresh_evidence(tests_failed=3), "tests_failed = 3")

    def test_record_pass_rejects_schema_invalid_evidence(self):
        bad = self.fresh_evidence()
        bad["gates_passed"] = ["configure", "build", "unit", "smoke"]
        self._assert_rejected(bad, "smoke")

    def test_record_pass_rejects_evidence_for_another_commit(self):
        self._assert_rejected(make_evidence(commit="abc1234"), "stale evidence")

    def test_record_pass_rejects_evidence_older_than_changed_code(self):
        self.begin()
        later = (self.eng / "evidence" / "M1.json").stat().st_mtime + 30
        os.utime(self.root / "engine" / "core" / "tlsf.cpp", (later, later))
        head = self.head()
        code, data, _ = self.call_json("record-pass", "--milestone", "M1")
        self.assertEqual(code, 1)
        self.assertIn("evidence is older than changed files engine/core/tlsf.cpp", json.dumps(data))
        self.assertEqual((self.ms("M1")["status"], self.head()), ("in_progress", head))

    def test_record_pass_rejects_evidence_left_over_from_failed_attempt(self):
        self.begin()
        self.assertEqual(self.call("record-fail", "--milestone", "M1", "--reason", "red")[0], 0)
        (self.root / "engine" / "core" / "tlsf.cpp").write_text("int tlsf() { return 2; }\n", encoding="utf-8")
        code, data, _ = self.call_json("record-pass", "--milestone", "M1")
        self.assertEqual(code, 1)
        self.assertIn("stale evidence", json.dumps(data))
        self.assertEqual(self.ms("M1")["status"], "in_progress")

    def test_record_pass_requires_evidence_file(self):
        self.call("start", "--milestone", "M1")
        code, _, err = self.call("record-pass", "--milestone", "M1")
        self.assertEqual(code, 1)
        self.assertIn("scripts/verify.py --milestone M1", err)

    def test_record_pass_never_bypasses_hooks(self):
        self.begin()
        hook = self.hooks / "pre-commit"
        hook.write_text("#!/bin/sh\necho blocked-by-hook >&2\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        head = self.head()
        code, _, err = self.call("record-pass", "--milestone", "M1")
        self.assertEqual(code, 1)
        self.assertIn("blocked-by-hook", err)
        self.assertEqual(self.head(), head)
        self.assertEqual(self.ms("M1")["status"], "in_progress")
        self.assertEqual(run_git(self.root, "diff", "--cached", "--name-only"), "")
        self.assertIn("--no-verify", SCRIPT.read_text())
        self.assertNotIn('"--no-verify"', SCRIPT.read_text())


# ----------------------------------------------------------------------------------------------
# record-fail: 3-strike flow, stash recoverability, commit policy
# ----------------------------------------------------------------------------------------------

class RecordFailTests(EngineCase):
    git_repo = True

    def dirty_attempt(self, n):
        (self.root / "engine" / "core" / "alloc.cpp").write_text(f"int alloc() {{ return 100{n}; }}\n",
                                                                  encoding="utf-8")
        (self.root / "engine" / "core" / f"attempt{n}.cpp").write_text(f"int a{n};\n", encoding="utf-8")

    def assert_tree_equals(self, base):
        diff = run_git(self.root, "diff", "--name-only", base, "--", ".", ":(exclude).engine",
                       f":(exclude){CHECKPOINT}")
        self.assertEqual(diff, "")
        untracked = run_git(self.root, "ls-files", "--others", "--exclude-standard", "--", ".",
                            ":(exclude).engine")
        self.assertEqual(untracked, "")
        self.assertEqual((self.root / "engine" / "core" / "alloc.cpp").read_text(), "int alloc() { return 1; }\n")

    def test_three_strike_flow_with_stash_recovery_and_escalation(self):
        original_base = self.head()
        (self.root / "build").mkdir()
        (self.root / "build" / "cache.bin").write_text("ignored\n", encoding="utf-8")
        self.assertEqual(self.call("start", "--milestone", "M1")[0], 0)
        reasons = ["TLSF bitmap off by one", "pool alignment breaks ASAN", "frame arena overflows"]
        for n, reason in enumerate(reasons, start=1):
            self.dirty_attempt(n)
            code, data, err = self.call_json("record-fail", "--milestone", "M1", "--reason", reason)
            self.assert_tree_equals(original_base)
            self.assertEqual((self.root / "build" / "cache.bin").read_text(), "ignored\n")
            self.assertEqual(self.ms("M1")["attempts"], n)
            self.assertIsNotNone(data["stash_ref"])
            if n < 3:
                self.assertEqual((code, self.ms("M1")["status"]), (0, "in_progress"))
            else:
                self.assertEqual(code, 3)
                self.assertIn("invoke engine-architect: escalate --milestone M1", err)
                self.assertEqual(self.ms("M1")["status"], "escalated")
        stashes = run_git(self.root, "stash", "list").splitlines()
        self.assertEqual(len(stashes), 3)
        self.assertIn("engine-builder M1 attempt 3: frame arena overflows", stashes[0])
        self.assertIn("engine-builder M1 attempt 1: TLSF bitmap off by one", stashes[2])
        patch = run_git(self.root, "stash", "show", "-p", "stash@{0}")
        self.assertIn("+int alloc() { return 1003; }", patch)
        esc = rjson(self.eng / "escalations" / "M1.json")
        refs = [run_git(self.root, "rev-parse", f"stash@{{{i}}}").strip() for i in (2, 1, 0)]
        history = esc.pop("history")
        self.assertEqual(esc, {"milestone": "M1", "attempts": 3, "reasons": reasons,
                               "blueprints": ["core-memory-and-cpp23", "jobs-and-threading"],
                               "fallback_option": "simpler rung for M1", "stash_refs": refs})
        self.assertEqual([(h["attempt"], h["reason"], h["stash_ref"], h["attempt_ref"]) for h in history],
                         [(n, r, ref, None) for n, r, ref in zip((1, 2, 3), reasons, refs)])
        progress = (self.eng / "progress.md").read_text()
        for ref in refs:
            self.assertIn(f"git stash apply {ref}", progress)
        run_git(self.root, "stash", "apply", refs[0])
        self.assertIn("return 1001", (self.root / "engine" / "core" / "alloc.cpp").read_text())
        self.assertTrue((self.root / "engine" / "core" / "attempt1.cpp").is_file())
        self.assertEqual(self.subjects(1), ["engine-state: M1 attempt 3 failed (escalated)"])
        code, data, _ = self.call_json("next")
        self.assertEqual((code, data["blocked"]), (1, ["M1"]))

    def test_auto_policy_commits_state_and_moves_base(self):
        self.call("start", "--milestone", "M1")
        old_base = self.ms("M1")["base_commit"]
        self.dirty_attempt(1)
        code, data, _ = self.call_json("record-fail", "--milestone", "M1", "--reason", "wrong approach")
        self.assertEqual(code, 0)
        self.assertEqual(self.subjects(2), ["engine-state: M1 attempt 1 failed", "M0 state"])
        self.assertEqual(self.ms("M1")["base_commit"], self.head())
        self.assertNotEqual(self.head(), old_base)
        self.assertEqual(run_git(self.root, "show", "--name-only", "--format=", "HEAD").split(),
                         [".engine/milestones.json", ".engine/progress.md", CHECKPOINT])

    def test_ask_policy_does_not_commit_state(self):
        wjson(self.eng / "host-conventions.json", make_conventions("ask"))
        run_git(self.root, "commit", "-q", "-am", "ask policy")
        self.call("start", "--milestone", "M1")
        base = self.head()
        self.dirty_attempt(1)
        code, data, _ = self.call_json("record-fail", "--milestone", "M1", "--reason", "nope")
        self.assertEqual(code, 0)
        self.assertIsNone(data["state_commit"])
        self.assertEqual(self.head(), base)
        self.assertEqual(self.ms("M1")["base_commit"], base)
        self.assertEqual(self.ms("M1")["attempts"], 1)
        self.assert_tree_equals(base)

    def test_record_fail_requires_in_progress_and_base_commit(self):
        code, _, err = self.call("record-fail", "--milestone", "M1", "--reason", "x")
        self.assertEqual(code, 1)
        self.assertIn("in_progress", err)
        self.assertEqual(self.ms("M1")["attempts"], 0)

    def test_record_fail_with_nothing_to_stash(self):
        self.call("start", "--milestone", "M1")
        code, data, _ = self.call_json("record-fail", "--milestone", "M1", "--reason", "design dead end")
        self.assertEqual(code, 0)
        self.assertIsNone(data["stash_ref"])
        self.assertEqual(run_git(self.root, "stash", "list"), "")
        self.assertIn("stash_ref: none", (self.eng / "progress.md").read_text())

    def test_record_fail_undoes_commits_made_during_attempt(self):
        self.call("start", "--milestone", "M1")
        base = self.ms("M1")["base_commit"]
        self.dirty_attempt(1)
        run_git(self.root, "add", "-A", "--", "engine")
        run_git(self.root, "commit", "-q", "-m", "wip inside attempt")
        wip = self.head()
        code, data, _ = self.call_json("record-fail", "--milestone", "M1", "--reason", "wip broke build")
        self.assertEqual(code, 0)
        self.assert_tree_equals(base)
        self.assertIn(f"head_before_reset: {wip}", (self.eng / "progress.md").read_text())
        self.assertEqual(run_git(self.root, "rev-parse", data["attempt_ref"]).strip(), wip)
        self.assertEqual(len(run_git(self.root, "stash", "list").splitlines()), 1)
        patch = run_git(self.root, "stash", "show", "-p", "--include-untracked", "stash@{0}")
        self.assertIn("+int alloc() { return 1001; }", patch)

    def test_record_fail_keeps_commits_when_nothing_is_dirty(self):
        self.call("start", "--milestone", "M1")
        base = self.ms("M1")["base_commit"]
        (self.root / "feature.cpp").write_text("committed work\n", encoding="utf-8")
        run_git(self.root, "add", "feature.cpp")
        run_git(self.root, "commit", "-q", "-m", "WIP attempt commit")
        wip = self.head()
        code, data, _ = self.call_json("record-fail", "--milestone", "M1", "--reason", "only commits")
        self.assertEqual(code, 0)
        self.assert_tree_equals(base)
        self.assertFalse((self.root / "feature.cpp").exists())
        ref = f"refs/engine-builder/M1/attempt-1-{wip[:12]}"
        self.assertEqual(data["attempt_ref"], ref)
        self.assertIn(ref, run_git(self.root, "for-each-ref", "--contains", wip, "--format=%(refname)"))
        self.assertEqual(run_git(self.root, "log", "-1", "--format=%s", ref).strip(), "WIP attempt commit")
        stashes = run_git(self.root, "stash", "list").splitlines()
        self.assertEqual(len(stashes), 1)
        self.assertIn("engine-builder M1 attempt 1: only commits", stashes[0])
        self.assertEqual(data["stash_ref"], run_git(self.root, "rev-parse", "stash@{0}").strip())
        self.assertIn("+committed work", run_git(self.root, "stash", "show", "-p", "stash@{0}"))
        progress = (self.eng / "progress.md").read_text()
        self.assertIn(f"attempt_ref: {ref}", progress)
        self.assertNotIn("stash_ref: none", progress)
        run_git(self.root, "stash", "apply", data["stash_ref"])
        self.assertEqual((self.root / "feature.cpp").read_text(), "committed work\n")

    def test_escalation_stash_refs_align_with_reasons(self):
        self.call("start", "--milestone", "M1")
        self.dirty_attempt(1)
        self.call("record-fail", "--milestone", "M1", "--reason", "first")
        self.call("record-fail", "--milestone", "M1", "--reason", "second, nothing written")
        self.dirty_attempt(3)
        code, _, _ = self.call("record-fail", "--milestone", "M1", "--reason", "third")
        self.assertEqual(code, 3)
        esc = rjson(self.eng / "escalations" / "M1.json")
        refs = [run_git(self.root, "rev-parse", f"stash@{{{i}}}").strip() for i in (1, 0)]
        self.assertEqual(esc["reasons"], ["first", "second, nothing written", "third"])
        self.assertEqual(esc["stash_refs"], [refs[0], None, refs[1]])
        self.assertEqual([h["attempt"] for h in esc["history"]], [1, 2, 3])
        self.assertEqual([h["stash_ref"] for h in esc["history"]], esc["stash_refs"])
        self.assertTrue(all(h["attempt_ref"] is None and h["head_before_reset"] for h in esc["history"]))

    def test_rejected_state_commit_leaves_nothing_staged(self):
        self.call("start", "--milestone", "M1")
        base = self.head()
        hook = self.hooks / "pre-commit"
        hook.write_text("#!/bin/sh\necho state-blocked >&2\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        self.dirty_attempt(1)
        code, data, _ = self.call_json("record-fail", "--milestone", "M1", "--reason", "hook says no")
        self.assertEqual(code, 0)
        self.assertIsNone(data["state_commit"])
        self.assertIn("state-blocked", data["warnings"][0])
        self.assertEqual(self.head(), base)
        self.assertEqual(run_git(self.root, "diff", "--cached", "--name-only"), "")
        self.assertEqual(self.ms("M1")["attempts"], 1)

    def test_reset_hard_rollback_policy_still_stashes(self):
        conv = make_conventions()
        conv["policies"]["rollback_strategy"] = "reset_hard"
        wjson(self.eng / "host-conventions.json", conv)
        run_git(self.root, "commit", "-q", "-am", "reset_hard policy")
        self.call("start", "--milestone", "M1")
        self.dirty_attempt(1)
        code, data, _ = self.call_json("record-fail", "--milestone", "M1", "--reason", "x")
        self.assertEqual(code, 0)
        self.assertIsNotNone(data["stash_ref"])
        self.assertTrue(any("always stashes" in n for n in data["notes"]))


    def test_untracked_engine_files_survive_rollback(self):
        self.call("start", "--milestone", "M1")
        wjson(self.eng / "evidence" / "M1.json", make_evidence(tests_failed=2))
        self.dirty_attempt(1)
        code, _, _ = self.call("record-fail", "--milestone", "M1", "--reason", "tests red")
        self.assertEqual(code, 0)
        self.assertEqual(rjson(self.eng / "evidence" / "M1.json")["tests_failed"], 2)
        self.assertIn("engine-builder M1 start", (self.root / CHECKPOINT).read_text())
        self.assertIn("engine-builder M1 fail", (self.root / CHECKPOINT).read_text())


class SubdirectoryRootTests(EngineCase):
    """The engine root is a subdirectory of a larger repository."""

    git_repo = True
    subdir = "game"

    def test_fail_then_pass_with_engine_root_below_repo_top(self):
        (self.top / "README.md").write_text("top\n", encoding="utf-8")
        run_git(self.top, "add", "-A")
        run_git(self.top, "commit", "-q", "-m", "readme")
        self.assertEqual(self.call_json("preflight")[0], 0)
        self.assertEqual(self.call("start", "--milestone", "M1")[0], 0)
        (self.top / "README.md").write_text("top changed\n", encoding="utf-8")
        (self.root / "engine" / "core" / "alloc.cpp").write_text("int alloc() { return 7; }\n", encoding="utf-8")
        code, data, _ = self.call_json("record-fail", "--milestone", "M1", "--reason", "bad idea")
        self.assertEqual(code, 0)
        self.assertEqual((self.top / "README.md").read_text(), "top\n")
        self.assertEqual((self.root / "engine" / "core" / "alloc.cpp").read_text(), "int alloc() { return 1; }\n")
        patch = run_git(self.top, "stash", "show", "-p", "stash@{0}")
        self.assertIn("+top changed", patch)
        self.assertIn("+int alloc() { return 7; }", patch)
        self.assertEqual(run_git(self.top, "show", "--name-only", "--format=", "HEAD").split(),
                         ["game/.engine/milestones.json", "game/.engine/progress.md", f"game/{CHECKPOINT}"])
        (self.root / "engine" / "core" / "tlsf.cpp").write_text("int tlsf();\n", encoding="utf-8")
        wjson(self.eng / "evidence" / "M1.json", self.fresh_evidence())
        code, data, _ = self.call_json("record-pass", "--milestone", "M1")
        self.assertEqual(code, 0, data)
        self.assertEqual(run_git(self.top, "status", "--porcelain"), "")
        self.assertEqual(self.ms("M1")["status"], "done")


# ----------------------------------------------------------------------------------------------
# brief
# ----------------------------------------------------------------------------------------------

class BriefTests(EngineCase):
    def brief(self, *extra, role="material_pbr", target="assets/raw/materials/steel.openpbr.json",
              fmt="openpbr_json"):
        return self.call_json("brief", "--milestone", "M1", "--role", role, "--target-path", target,
                              "--format", fmt, *extra)

    def test_brief_is_schema_valid_written_and_numbered(self):
        code, data, _ = self.brief()
        self.assertEqual(code, 0)
        self.assertEqual(data["brief_path"], ".engine/briefs/AB-0001.json")
        stored = rjson(self.eng / "briefs" / "AB-0001.json")
        self.assertEqual(stored, data["brief"])
        self.assertEqual(bc.schema_errors("asset-request-brief", stored), [])
        self.assertEqual(stored["lint_cmd"],
                         "python3 tools/validators/asset_lint.py assets/raw/materials/steel.openpbr.json "
                         "--briefs .engine/briefs --json")
        self.assertEqual(stored["conventions"], {"up_axis": "+Y", "forward_axis": "-Z", "handedness": "right",
                                                 "unit_meters": 1.0, "normal_map_y": "+Y_opengl",
                                                 "tangent_space": "mikktspace"})
        wjson(self.eng / "briefs" / "AB-0007.json", dict(stored, brief_id="AB-0007"))
        code, data, _ = self.brief()
        self.assertEqual(data["brief"]["brief_id"], "AB-0008")
        self.assertEqual(self.call_json("validate")[0], 0)

    def test_brief_provider_is_highest_priority_with_verified_tiebreak_and_format(self):
        _, data, _ = self.brief()
        self.assertEqual(data["brief"]["provider_id"], "mcp:pbr-b")
        self.assertEqual(data["provider"]["kind"], "mcp_tool")
        _, data, _ = self.brief(target="assets/raw/textures/steel_base_color.png", fmt="png")
        self.assertEqual(data["brief"]["provider_id"], "cli:texgen")
        self.assertEqual(data["delegation"], "run: tools/texgen .engine/briefs/AB-0002.json")

    def test_brief_delegation_for_agent_role_and_fallback(self):
        _, data, _ = self.brief(role="mesh_3d", target="assets/raw/meshes/crate.glb", fmt="glb")
        self.assertEqual(data["provider"]["kind"], "agent_role")
        self.assertIn("spawn the host role technical-artist as a subagent", data["delegation"])
        _, data, _ = self.brief(role="audio_sfx", target="assets/raw/audio/jump.wav", fmt="wav",
                                *["--sample-rate", "48000", "--channels", "1", "--duration", "0.4"])
        self.assertEqual(data["provider"]["kind"], "procedural_fallback")
        self.assertTrue(data["delegation"].startswith("run the generator (it does not read briefs"))
        self.assertEqual(data["delegation_commands"], [
            "python3 tools/asset-pipeline/procedural_assets.py --out build/procedural "
            "--lint-with tools/validators/asset_lint.py",
            "mkdir -p assets/raw/audio",
            "cp build/procedural/tone_440hz.wav assets/raw/audio/jump.wav",
            "python3 tools/validators/asset_lint.py assets/raw/audio/jump.wav --briefs .engine/briefs --json"])
        self.assertEqual(data["brief"]["budgets"], {"sample_rate_hz": 48000, "channels": 1, "duration_s": 0.4})
        self.assertEqual(data["brief"]["color_spaces"], {})

    def test_brief_fallback_for_builtin_locator_and_python_cli(self):
        providers = make_providers()
        providers["roles"]["pbr_math"]["bindings"][0]["locator"] = "builtin:reference-formulas"
        providers["roles"]["texture_paint_3d"]["bindings"].insert(
            0, binding("cli:paint", "cli", 60, formats=["png"], locator="tools/paint gen.py"))
        wjson(self.eng / "content-providers.json", providers)
        code, data, _ = self.brief(role="pbr_math", target="assets/raw/formulas/ggx.md", fmt="reference_formula")
        self.assertEqual(code, 0)
        self.assertIn("builtin:reference-formulas has no generator command", data["delegation"])
        self.assertNotIn("run the generator", data["delegation"])
        self.assertEqual(data["delegation_commands"],
                         ["python3 tools/validators/asset_lint.py assets/raw/formulas/ggx.md --briefs .engine/briefs "
                          "--json"])
        _, data, _ = self.brief(role="texture_paint_3d", target="assets/raw/textures/rust.png", fmt="png")
        self.assertEqual(data["delegation_commands"], ["python3 'tools/paint gen.py' .engine/briefs/AB-0002.json"])
        _, data, _ = self.brief()
        self.assertEqual(data["provider"]["kind"], "mcp_tool")
        self.assertEqual(data["delegation_commands"], [])

    def test_brief_fallback_without_standin_is_honest(self):
        providers = make_providers()
        providers["roles"]["material_pbr"]["bindings"] = [fallback("material_pbr")]
        wjson(self.eng / "content-providers.json", providers)
        _, data, _ = self.brief()
        self.assertIn("no stand-in for material_pbr/openpbr_json", data["delegation"])
        self.assertIn("by hand", data["delegation"])
        _, data, _ = self.brief(role="terrain_world", target="assets/raw/terrain/island.exr", fmt="heightfield_exr")
        self.assertIn("add a deterministic generator", data["delegation"])
        self.assertTrue(data["delegation_commands"][0].startswith("python3 tools/asset-pipeline/procedural_assets.py"))

    @unittest.skipUnless(M0_GENERATOR.is_file() and M0_LINT.is_file(), "engine-architect M0 skeleton not installed")
    def test_fallback_commands_run_against_the_m0_generator(self):
        for rel, src in (("tools/asset-pipeline/procedural_assets.py", M0_GENERATOR),
                         ("tools/validators/asset_lint.py", M0_LINT)):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, self.root / rel)
        cases = [("audio_sfx", "assets/raw/audio/jump.wav", "wav"), ("mesh_3d", "assets/raw/meshes/ball.glb", "glb"),
                 ("texture_paint_3d", "assets/raw/textures/c.png", "png"),
                 ("skeletal_anim_3d", "assets/raw/chars/rig.glb", "glb"),
                 ("sprite_2d", "assets/raw/ui/font.png", "png")]
        providers = make_providers()
        providers["roles"]["mesh_3d"]["bindings"] = [fallback("mesh_3d")]
        wjson(self.eng / "content-providers.json", providers)
        for role, target, fmt in cases:
            code, data, _ = self.brief(role=role, target=target, fmt=fmt)
            self.assertEqual(code, 0)
            for cmd in data["delegation_commands"]:
                proc = subprocess.run(cmd, shell=True, cwd=str(self.root), capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, f"{cmd}\n{proc.stdout}\n{proc.stderr}")
            self.assertTrue((self.root / target).is_file(), target)

    def test_brief_color_space_defaults(self):
        _, data, _ = self.brief()
        spaces = data["brief"]["color_spaces"]
        self.assertEqual(spaces["base_color"], "srgb")
        for slot in ("normal", "orm", "roughness", "metallic", "height"):
            self.assertEqual(spaces[slot], "linear")
        _, data, _ = self.brief(target="assets/raw/textures/steel.exr", fmt="exr")
        self.assertEqual(set(data["brief"]["color_spaces"].values()), {"linear"})

    def test_brief_budget_flags_and_acceptance(self):
        _, data, _ = self.brief("--max-triangles", "5000", "--max-bones", "64", "--max-influences", "4",
                                role="skeletal_anim_3d", target="assets/raw/chars/hero.glb", fmt="glb")
        brief = data["brief"]
        self.assertEqual(brief["budgets"], {"max_triangles": 5000, "max_bones": 64, "max_influences": 4})
        self.assertTrue(brief["acceptance"][0].startswith("`python3 tools/validators/asset_lint.py"))
        self.assertIn("triangle count <= 5000", brief["acceptance"])
        self.assertIn("bone influences per vertex <= 4", brief["acceptance"])
        self.assertTrue(any("not in M1.required_capabilities" in w for w in data["warnings"]))
        _, data, _ = self.brief("--resolution", "2048", "2048", "--texel-density", "512",
                                target="assets/raw/textures/steel_n.png", fmt="png")
        self.assertEqual(data["brief"]["budgets"], {"resolution": [2048, 2048], "texel_density_px_per_m": 512.0})

    def test_brief_rejects_target_paths_outside_assets_raw(self):
        for target in ("assets/cooked/steel.openpbr.json", "assets/raw/../cooked/steel.openpbr.json",
                       "/abs/assets/raw/steel.openpbr.json", "art_source/steel.openpbr.json",
                       "assets/raw/", "assets/raw//steel.openpbr.json", "assets/raw/a b.openpbr.json"):
            code, _, err = self.brief(target=target)
            self.assertEqual(code, 2, target)
            self.assertIn("assets/raw/", err)
        self.assertFalse((self.eng / "briefs").exists())

    def test_brief_rejects_format_extension_mismatch_and_bad_budget(self):
        code, _, err = self.brief(target="assets/raw/materials/steel.glb")
        self.assertEqual(code, 2)
        self.assertIn("required by format openpbr_json", err)
        code, _, _ = self.brief("--max-bones", "5000")
        self.assertEqual(code, 2)
        code, _, _ = self.brief("--max-influences", "6")
        self.assertEqual(code, 2)

    def test_brief_json_formats_need_linted_suffixes(self):
        # A plain .json target would be skipped by asset_lint, so its lint acceptance line could pass vacuously.
        for target, fmt, suffix in (("assets/raw/mat.json", "openpbr_json", ".openpbr.json"),
                                    ("assets/raw/ui/sheet.json", "atlas_json", ".atlas.json"),
                                    ("assets/raw/formulas/ggx.json", "reference_formula", ".formula.json")):
            code, _, err = self.brief(target=target, fmt=fmt)
            self.assertEqual(code, 2, target)
            self.assertIn(suffix, err)
        self.assertEqual(bc.FORMAT_SUFFIXES["atlas_json"], (".atlas.json",))

    def test_brief_png_allows_sidecar_and_mesh_faces_gltf_front(self):
        _, data, _ = self.brief(target="assets/raw/textures/steel_base_color.png", fmt="png")
        last = data["brief"]["acceptance"][-1]
        self.assertIn("assets/raw/textures/steel_base_color.png.meta.json", last)
        self.assertIn("color_spaces[usage]", last)
        providers = make_providers()
        providers["roles"]["texture_paint_3d"]["bindings"].insert(0, binding("skill:paint", "sibling_skill", 80,
                                                                             formats=["png"]))
        wjson(self.eng / "content-providers.json", providers)
        _, data, _ = self.brief(role="texture_paint_3d", target="assets/raw/textures/rust.png", fmt="png")
        self.assertIn("rust.png and its sidecar assets/raw/textures/rust.png.meta.json", data["delegation"])
        _, data, _ = self.brief(role="mesh_3d", target="assets/raw/meshes/crate.glb", fmt="glb")
        text = " ".join(data["brief"]["acceptance"])
        self.assertNotIn("-Z forward", text)
        self.assertIn("front faces +Z", text)
        self.assertEqual(data["brief"]["conventions"]["forward_axis"], "-Z")
        self.assertTrue(data["brief"]["acceptance"][-1].endswith("crate.glb and nothing else under assets/raw/"))

    @unittest.skipUnless(M0_LINT.is_file(), "engine-architect M0 skeleton not installed")
    def test_brief_budgets_reach_asset_lint(self):
        # An 8-influence brief must be satisfiable: lint_cmd applies the brief's max_influences (and other budgets).
        spec = importlib.util.spec_from_file_location("m0_asset_lint", M0_LINT)
        lint = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(lint)
        (self.root / "tools" / "validators").mkdir(parents=True)
        shutil.copyfile(M0_LINT, self.root / "tools" / "validators" / "asset_lint.py")
        target = "assets/raw/chars/rig.gltf"
        tri = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
        doc = lint._gltf(tri, weights=[(0.2, 0.2, 0.2, 0.2)] * 3, joints=[(0, 1, 2, 3)] * 3, skin_joints=8,
                         weights1=[(0.1, 0.1, 0.0, 0.0)] * 3, joints1=[(4, 5, 0, 0)] * 3)
        wjson(self.root / target, doc)
        providers = make_providers()
        providers["roles"]["skeletal_anim_3d"]["bindings"][0]["formats_out"] = ["gltf", "glb"]
        wjson(self.eng / "content-providers.json", providers)
        for extra, expect in ((("--max-influences", "4"), 1), (("--max-influences", "8"), 0)):
            code, data, _ = self.brief(*extra, role="skeletal_anim_3d", target=target, fmt="gltf")
            self.assertEqual(code, 0)
            proc = subprocess.run(data["brief"]["lint_cmd"], shell=True, cwd=str(self.root), capture_output=True,
                                  text=True)
            self.assertEqual(proc.returncode, expect, proc.stdout + proc.stderr)
            report = json.loads(proc.stdout)
            rules = {d["rule"] for d in report["diagnostics"] if d["severity"] == "error"}
            self.assertEqual(rules, {"gltf.skin_influences"} if expect else set(), extra)

    def test_brief_no_provider_for_format_fails(self):
        code, _, err = self.brief(target="assets/raw/materials/steel.wav", fmt="wav")
        self.assertEqual(code, 1)
        self.assertIn("emits format wav", err)

    def test_example_brief_template_is_schema_valid(self):
        data = rjson(EXAMPLE_BRIEF)
        self.assertEqual(bc.schema_errors("asset-request-brief", data), [])
        self.assertEqual(data["role"], "material_pbr")
        self.assertEqual(data["target_path"], "assets/raw/materials/brushed_steel.openpbr.json")
        bc.check_target_path(data["target_path"], data["format"])


# ----------------------------------------------------------------------------------------------
# log and CLI surface
# ----------------------------------------------------------------------------------------------

class LogAndCliTests(EngineCase):
    def test_log_appends_heading(self):
        code, _, _ = self.call("log", "--message", "resumed after reboot")
        self.assertEqual(code, 0)
        code, _, _ = self.call("log", "--milestone", "M1", "--message", "picked TLSF")
        text = (self.eng / "progress.md").read_text()
        self.assertIn(f"## {FIXED_NOW} engine-builder - note\n\n- resumed after reboot\n", text)
        self.assertIn(f"## {FIXED_NOW} engine-builder M1 note\n\n- picked TLSF\n", text)

    def test_unknown_milestone_is_usage_error(self):
        code, _, err = self.call("next")
        self.assertEqual(code, 0)
        code, _, err = cli("start", "--root", self.root, "--milestone", "M42")
        self.assertEqual(code, 2)
        self.assertIn("unknown milestone M42", err)

    def test_cli_help_and_usage_errors_via_subprocess(self):
        for cmd in ([], ["status"], ["next"], ["preflight"], ["start"], ["record-pass"], ["record-fail"],
                    ["brief"], ["log"], ["validate"]):
            proc = subprocess.run([sys.executable, str(SCRIPT), *cmd, "--help"], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, cmd)
        proc = subprocess.run([sys.executable, str(SCRIPT), "record-fail", "--root", str(self.root)],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        proc = subprocess.run([sys.executable, str(SCRIPT), "validate", "--root", str(self.root)],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_output_is_deterministic(self):
        first = self.call("next")[1]
        second = self.call("next")[1]
        self.assertEqual(first, second)
        self.assertEqual(json.loads(first), json.loads(json.dumps(json.loads(first), sort_keys=True)))


class ResidencyCheckTests(unittest.TestCase):
    """preflight re-checks the architect's content-residency assumption against cooked bytes."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="residency_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def cook(self, rel, mb):
        f = self.tmp / "assets" / "cooked" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"\0" * int(mb * 1024 * 1024))

    def profile(self, residency, budget=8):
        return {"performance": {"content_residency": residency, "memory_budget_mb": budget}}

    def test_not_checked_without_cooked_content(self):
        self.assertEqual(bc.residency_check(self.tmp, self.profile("resident"))["status"], "not_checked")

    def test_resident_within_half_budget(self):
        self.cook("sprites.bin", 3)
        self.assertEqual(bc.residency_check(self.tmp, self.profile("resident"))["status"], "ok")

    def test_resident_outgrown_points_to_per_level(self):
        self.cook("levels/a/data.bin", 3)
        self.cook("levels/b/data.bin", 3)
        r = bc.residency_check(self.tmp, self.profile("resident"))
        self.assertEqual(r["status"], "outgrown")
        self.assertIn("for per_level loading", r["message"])

    def test_per_level_uses_the_largest_level(self):
        self.cook("levels/a/data.bin", 3)
        self.cook("levels/b/data.bin", 3)
        self.assertEqual(bc.residency_check(self.tmp, self.profile("per_level"))["status"], "ok")
        self.cook("levels/c/data.bin", 5)
        r = bc.residency_check(self.tmp, self.profile("per_level"))
        self.assertEqual((r["status"], r["largest_level_mb"]), ("outgrown", 5.0))
        self.assertIn("for streamed loading", r["message"])

    def test_streamed_never_outgrows(self):
        self.cook("levels/a/data.bin", 6)
        self.assertEqual(bc.residency_check(self.tmp, self.profile("streamed"))["status"], "ok")


class CatalogScopeTests(unittest.TestCase):
    def test_scope_lists_only_this_milestones_kept_modules(self):
        tmp = Path(tempfile.mkdtemp(prefix="scope_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.assertIsNone(bc.catalog_scope(tmp, ["rendering-2d-and-3d"]))
        wjson(tmp / ".engine" / "pruning.json", {
            "kept": ["renderer", "rhi", "ai"], "crossed_off": ["jobs"], "seam_only": ["xr"],
            "defaults": {"renderer": {"choice": "sprite batcher"}, "rhi": {"choice": "SDL_GPU"},
                         "ai": {"choice": "grid A*"}},
            "blueprint_of": {"renderer": "rendering-2d-and-3d", "rhi": "hal-rhi-and-shaders",
                             "ai": "navigation-ai-and-crowds"},
            "constraints": [], "conflicts": []})
        scope = bc.catalog_scope(tmp, ["rendering-2d-and-3d"])
        self.assertEqual(scope["kept_modules"], {"renderer": {"choice": "sprite batcher"}})
        self.assertEqual(scope["do_not_build"], ["jobs", "xr"])


if __name__ == "__main__":
    unittest.main()
