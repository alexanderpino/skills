#!/usr/bin/env python3
"""unittest suite for scripts/architect_ctl.py (stdlib only; no network)."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "architect_ctl.py"
sys.path.insert(0, str(HERE.parent))
import architect_ctl as ac  # noqa: E402

FIXED_UTC = "2026-12-11T09:00:00Z"


class FakeHost(ac.HostEnv):
    """Deterministic host: every program lookup and run is answered from tables."""

    def __init__(self, system="Linux", machine="x86_64", tools=None, outputs=None, files=None, dirs=None,
                 env=None, cores=8, run_rc=None):
        super().__init__(env or {"HOME": "/nonexistent-home", "PATH": ""})
        self._system, self._machine, self._cores = system, machine, cores
        self.tools = tools or {}
        self.outputs = outputs or {}
        self.files = files or {}
        self.dirs = dirs or {}
        self.run_rc = run_rc
        self.calls = []

    def which(self, name):
        return self.tools.get(name)

    def run(self, argv, timeout=10.0, cwd=None):
        argv = list(argv)
        self.calls.append(argv)
        if argv and argv[0] == "git":
            return ac.HostEnv().run(argv, timeout, cwd)
        key = (Path(argv[0]).name, argv[1] if len(argv) > 1 else "")
        if key in self.outputs:
            return self.outputs[key]
        if self.run_rc is not None:
            return self.run_rc(argv)
        return 127, "", "not found"

    def system(self):
        return self._system

    def machine(self):
        return self._machine

    def release(self):
        return "6.0-test"

    def cpu_count(self):
        return self._cores

    def read_text(self, path):
        return self.files.get(str(path))

    def listdir(self, path):
        return sorted(self.dirs.get(str(path), []))

    def exists(self, path):
        return str(path) in self.files or str(path) in self.dirs

    def python(self):
        return "/usr/bin/python3"


def linux_host(**kw):
    tools = {"g++": "/usr/bin/g++", "clang++": "/usr/bin/clang++", "cmake": "/usr/bin/cmake",
             "ninja": "/usr/bin/ninja", "git": "/usr/bin/git", "vulkaninfo": "/usr/bin/vulkaninfo",
             "glslangValidator": "/usr/bin/glslangValidator"}
    outputs = {
        ("g++", "--version"): (0, "g++ (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0\n", ""),
        ("clang++", "--version"): (0, "Ubuntu clang version 18.1.3 (1ubuntu1)\n", ""),
        ("clang++", "-print-resource-dir"): (0, "/usr/lib/llvm-18/lib/clang/18\n", ""),
        ("cmake", "--version"): (0, "cmake version 3.28.3\n", ""),
        ("ninja", "--version"): (0, "1.11.1\n", ""),
        ("glslangValidator", "--version"): (0, "Glslang Version: 11:14.0.0\n", ""),
        ("vulkaninfo", "--summary"): (0, "Devices:\n========\nGPU0:\n\tapiVersion = 1.3.255\n"
                                         "\tdeviceType = PHYSICAL_DEVICE_TYPE_CPU\n"
                                         "\tdeviceName = llvmpipe (LLVM 17.0.6, 256 bits)\n", ""),
    }
    files = {"/sys/devices/system/cpu/cpu0/cache/index0/coherency_line_size": "64\n",
             "/proc/cpuinfo": "processor : 0\nflags : fpu sse2 sse4_1 sse4_2 avx avx2 fma\n",
             "/usr/lib/llvm-18/lib/clang/18/lib/linux/libclang_rt.msan-x86_64.a": ""}
    dirs = {"/usr/share/vulkan/icd.d": ["lvp_icd.x86_64.json"],
            "/usr/share/vulkan/explicit_layer.d": ["VkLayer_khronos_validation.json"]}
    tools.update(kw.pop("tools", {}))
    outputs.update(kw.pop("outputs", {}))
    files.update(kw.pop("files", {}))
    dirs.update(kw.pop("dirs", {}))
    return FakeHost(tools=tools, outputs=outputs, files=files, dirs=dirs, **kw)


def run_cli(argv, host=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ac.main(argv, host or FakeHost())
    return code, out.getvalue(), err.getvalue()


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def tree_hashes(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def make_fake_skeleton(base: Path) -> Path:
    skel = base / "skel"
    write(skel / "CMakeLists.txt", "cmake_minimum_required(VERSION 3.28)\nproject(__ENGINE_SLUG__ CXX)\n"
                                   "# engine: __ENGINE_NAME__\n")
    write(skel / "scripts" / "verify.py", "#!/usr/bin/env python3\nENGINE = '__ENGINE_NAME__'\n")
    os.chmod(skel / "scripts" / "verify.py", 0o755)
    write(skel / "engine" / "core" / "include" / "engine" / "core" / "core.h", "#pragma once\n")
    (skel / "tests" / "golden").mkdir(parents=True)
    (skel / "tests" / "golden" / "m0_reference.ppm").write_bytes(b"P6\n1 1\n255\n\x00\x00\x00")
    return skel


def make_host_framework(root: Path, mode="collaborative"):
    write(root / "project.yaml", f"""# host config
engine:
  name: StarForge
  code_root: engine/
  test_root: tests/
commands:
  build: "cmake --build build"   # comment after value
  test: ctest --test-dir build
docs:
  adr_dir: docs/architecture/decisions
modes:
  automation: {mode}
performance:
  target_fps: 60
  budgets:
    frame_ms: 16.6
platforms:
  - windows
  - linux
anchors: &unsupported {{a: 1}}
""")
    write(root / "CLAUDE.md", "# Project\n\n@docs/agents/extra.md\n\n## Definition of Done\n\n- tests pass\n\n"
                              "Session checkpoint: write production/session-state/active.md after each task.\n")
    write(root / "docs" / "agents" / "extra.md", "Never commit without explicit user approval.\n")
    write(root / "AGENTS.md", "# Agents\n\nUse the roster.\n")
    write(root / "docs" / "architecture" / "decisions" / "ADR-0007-use-sdl3.md",
          "# ADR-0007: Use SDL3\n\n## Status\n\nAccepted\n\n## Context\n\nx\n")
    write(root / "docs" / "architecture" / "decisions" / "ADR-0003-old.md", "# ADR-0003\n\nStatus: Accepted\n")
    agents = root / ".claude" / "agents"
    write(agents / "engine-programmer.md", "---\nname: engine-programmer\ndescription: Owns the memory allocator "
                                           "and core engine systems.\ntools: Read, Write, Edit\nmodel: sonnet\n---\nBody\n")
    write(agents / "graphics-programmer.md", "---\nname: graphics-programmer\ndescription: Lighting, shadow and "
                                             "post-process graphics features.\ntools: [Read, Write]\n---\n")
    write(agents / "technical-director.md", "---\nname: technical-director\ndescription: Technical director and "
                                            "engine authority for architecture decisions.\ntools: Read\n---\n")
    write(agents / "qa-lead.md", "---\nname: qa-lead\ndescription: QA lead owning the test plan.\ntools: Read\n---\n")
    write(agents / "technical-artist.md", "---\nname: technical-artist\ndescription: Artist creating 3D model "
                                          "props, hand-painted textures and PBR materials.\ntools: Read, Write\n---\n")
    write(root / ".claude" / "rules" / "engine-code.md",
          "---\npaths:\n  - \"engine/**\"\n  - \"src/core/**\"\n---\nRule body\n")
    write(root / ".claude" / "skills" / "architecture-decision" / "SKILL.md",
          "---\nname: architecture-decision\ndescription: Write an ADR for a decision.\n---\n")
    write(root / ".claude" / "skills" / "code-review" / "SKILL.md",
          "---\nname: code-review\ndescription: Review a diff.\n---\n")
    (root / "openspec" / "changes").mkdir(parents=True)
    write(root / "production" / "session-state" / "active.md", "state\n")


class EnvCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="architect-test-"))
        self._env = {k: os.environ.get(k) for k in ("ARCHITECT_CTL_FIXED_UTC", "ARCHITECT_CTL_SKELETON_DIR")}
        os.environ["ARCHITECT_CTL_FIXED_UTC"] = FIXED_UTC
        self.skel = make_fake_skeleton(self.tmp)
        os.environ["ARCHITECT_CTL_SKELETON_DIR"] = str(self.skel)
        self.root = self.tmp / "repo"
        self.root.mkdir()

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def load(self, name):
        return json.loads((self.root / ".engine" / name).read_text(encoding="utf-8"))

    def init(self, prompt="2D bullet hell roguelike, solo dev, 12 months", *extra, expect=0):
        code, out, err = run_cli(["init", "--root", str(self.root), "--prompt", prompt, *extra], linux_host())
        self.assertEqual(code, expect, out + err)
        return json.loads(out) if out.strip().startswith("{") else {}


# ------------------------------------------------------------------------------------------------
class SchemaValidatorTests(unittest.TestCase):
    def test_valid_document_has_no_errors(self):
        schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "integer", "minimum": 1}}}
        self.assertEqual(ac.validate_instance({"a": 3}, schema), [])

    def test_type_lists_null_and_bool_vs_integer(self):
        schema = {"type": ["string", "null"]}
        self.assertEqual(ac.validate_instance(None, schema), [])
        self.assertTrue(ac.validate_instance(5, schema))
        self.assertTrue(ac.validate_instance(True, {"type": "integer"}))
        self.assertEqual(ac.validate_instance(2.0, {"type": "integer"}), [])
        self.assertTrue(ac.validate_instance(True, {"const": 1}))
        self.assertEqual(ac.validate_instance(1, {"const": 1.0}), [])

    def test_enum_required_additional_properties(self):
        schema = {"type": "object", "additionalProperties": False, "required": ["k"],
                  "properties": {"k": {"enum": ["a", "b"]}}}
        errs = ac.validate_instance({"k": "c", "x": 1}, schema)
        self.assertTrue(any("$.k" in e for e in errs))
        self.assertTrue(any("unexpected property 'x'" in e for e in errs))
        self.assertTrue(any("missing required property 'k'" in e for e in ac.validate_instance({}, schema)))
        typed = {"type": "object", "additionalProperties": {"type": "number"}}
        self.assertTrue(ac.validate_instance({"x": "s"}, typed))

    def test_array_keywords(self):
        schema = {"type": "array", "items": {"type": "string", "minLength": 2, "pattern": "^a"},
                  "minItems": 1, "maxItems": 2, "uniqueItems": True}
        self.assertEqual(ac.validate_instance(["ab"], schema), [])
        errs = ac.validate_instance(["ab", "ab", "b"], schema)
        joined = "\n".join(errs)
        for word in ("more than 2", "not unique", "$[2]"):
            self.assertIn(word, joined)
        self.assertTrue(ac.validate_instance([], schema))

    def test_numeric_bounds_and_ref(self):
        schema = {"$defs": {"n": {"type": "number", "minimum": 0, "maximum": 10}},
                  "type": "object", "properties": {"v": {"$ref": "#/$defs/n"}}}
        self.assertEqual(ac.validate_instance({"v": 5}, schema), [])
        self.assertTrue(any("maximum" in e for e in ac.validate_instance({"v": 11}, schema)))
        self.assertTrue(any("minimum" in e for e in ac.validate_instance({"v": -1}, schema)))

    def test_unknown_keyword_rejected_loudly(self):
        with self.assertRaises(ac.SchemaError):
            ac.check_schema({"type": "object", "properties": {"a": {"oneOf": [{"type": "string"}]}}})
        with self.assertRaises(ac.SchemaError):
            ac.check_schema({"$ref": "other.json#/x"})

    def test_all_contract_schemas_load(self):
        for kind in ac.SCHEMA_FILES:
            self.assertIsInstance(ac.load_schema(kind), dict)


class YamlSubsetTests(unittest.TestCase):
    def test_nested_maps_lists_comments(self):
        data = ac.parse_yaml_subset("a:\n  b: 'x # not comment'  # comment\n  c: 3\n  d: [1, two]\nlist:\n"
                                    "  - one\n  - two\nflag: yes\nnum: 1.5\n")
        self.assertEqual(data["a"], {"b": "x # not comment", "c": 3, "d": [1, "two"]})
        self.assertEqual(data["list"], ["one", "two"])
        self.assertIs(data["flag"], True)
        self.assertEqual(data["num"], 1.5)

    def test_unsupported_constructs_never_crash(self):
        weird = "a: &x {b: 1}\n? complex\n: key\n- stray\n\tc: |\n  block\n    text\nd:\n- e\n- f: 1\n  g: 2\n"
        data = ac.parse_yaml_subset(weird)
        self.assertIsInstance(data, (dict, list))
        self.assertEqual(ac.parse_yaml_subset(""), {})
        self.assertEqual(ac.parse_yaml_subset("key: >\n  folded\n  text\n")["key"], "folded text")


# ------------------------------------------------------------------------------------------------
class ProbeHostTests(unittest.TestCase):
    def test_linux_probe_schema_valid_with_lavapipe(self):
        caps = ac.probe_host(linux_host(), compile_check=False)
        self.assertEqual(ac.schema_errors("host-capabilities", caps), [])
        self.assertEqual(caps["cpu"]["cache_line_bytes"], 64)
        self.assertEqual(caps["cpu"]["cache_line_source"], "sysfs")
        self.assertIn("avx2", caps["cpu"]["simd"])
        ids = {c["id"]: c for c in caps["compilers"]}
        self.assertTrue(ids["gcc"]["cxx23"] and ids["clang"]["cxx23"])
        self.assertEqual(ids["gcc"]["cxx23_probe"], "version_heuristic")
        self.assertTrue(caps["build_tools"]["cmake"]["meets_min"])
        self.assertEqual(caps["gpu"]["devices"][0]["kind"], "software")
        self.assertIn("lavapipe", caps["gpu"]["software_rasterizers"])
        self.assertEqual(caps["verification_backends"], ["null", "cpu_reference", "lavapipe", "null_xr"])
        self.assertTrue(caps["sanitizers"]["msan"])

    def test_macos_arm64_defaults(self):
        host = FakeHost(system="Darwin", machine="arm64",
                        tools={"clang++": "/usr/bin/clang++"},
                        outputs={("clang++", "--version"): (0, "Apple clang version 16.0.0 (clang-1600)\n", "")})
        caps = ac.probe_host(host)
        self.assertEqual((caps["cpu"]["cache_line_bytes"], caps["cpu"]["cache_line_source"]), (128, "arch_default"))
        self.assertEqual(caps["compilers"][0]["id"], "apple_clang")
        self.assertIn("metal", caps["verification_backends"])
        self.assertFalse(caps["sanitizers"]["msan"])
        self.assertFalse(caps["build_tools"]["cmake"]["meets_min"])
        self.assertIsNone(caps["build_tools"]["cmake"]["path"])
        self.assertEqual(ac.schema_errors("host-capabilities", caps), [])

    def test_msan_heuristic_requires_runtime_library(self):
        host = linux_host()
        host.files.pop("/usr/lib/llvm-18/lib/clang/18/lib/linux/libclang_rt.msan-x86_64.a")
        self.assertFalse(ac.probe_host(host)["sanitizers"]["msan"])

    def test_old_compiler_and_gcc_only_never_claims_msan(self):
        host = linux_host(tools={"clang++": None}, outputs={("g++", "--version"): (0, "g++ 12.2.0\n", "")})
        host.tools.pop("clang++")
        caps = ac.probe_host(host)
        gcc = caps["compilers"][0]
        self.assertEqual((gcc["id"], gcc["cxx23"], gcc["cxx23_probe"]), ("gcc", False, "version_heuristic"))
        self.assertFalse(caps["sanitizers"]["msan"])
        self.assertTrue(caps["sanitizers"]["asan"])

    def test_compile_check_records_compiled_and_flags(self):
        host = linux_host(run_rc=lambda argv: (0, "", ""))
        host.tools.pop("clang++")
        caps = ac.probe_host(host, compile_check=True)
        self.assertEqual(caps["compilers"][0]["cxx23_probe"], "compiled")
        self.assertTrue(caps["compilers"][0]["cxx23"])
        self.assertTrue(any("-std=c++23" in c for c in host.calls))
        self.assertTrue(any("-fsanitize=thread" in c for c in host.calls))
        self.assertFalse(any("-fsanitize=memory" in c for c in host.calls))
        self.assertFalse(caps["sanitizers"]["msan"])

    def test_monado_runtime_and_missing_validation_layer(self):
        host = linux_host(env={"XR_RUNTIME_JSON": "/opt/xr/monado.json", "HOME": "/h", "PATH": ""},
                          files={"/opt/xr/monado.json": '{"runtime": {"name": "Monado"}}'},
                          dirs={"/usr/share/vulkan/explicit_layer.d": []})
        caps = ac.probe_host(host)
        self.assertEqual(caps["xr"], {"openxr_runtime": "/opt/xr/monado.json", "headless_capable": True})
        self.assertIn("monado_headless", caps["verification_backends"])
        self.assertNotIn("lavapipe", caps["verification_backends"])
        self.assertFalse(caps["gpu"]["vulkan_validation_layer"])

    def test_probe_host_cli_writes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run_cli(["probe-host", "--root", tmp], linux_host())
            self.assertEqual(code, 0)
            written = json.loads((Path(tmp) / ".engine" / "host-capabilities.json").read_text())
            self.assertEqual(written, json.loads(out))


# ------------------------------------------------------------------------------------------------
class DiscoverHostTests(EnvCase):
    def test_synthetic_framework_collaborative(self):
        make_host_framework(self.root)
        before = tree_hashes(self.root)
        code, out, err = run_cli(["discover-host", "--root", str(self.root)])
        self.assertEqual(code, 0, err)
        conv = json.loads(out)
        after = tree_hashes(self.root)
        self.assertEqual({k: v for k, v in after.items() if not k.startswith(".engine/")}, before)
        self.assertEqual([k for k in after if k.startswith(".engine/")], [".engine/host-conventions.json"])
        self.assertEqual(ac.schema_errors("host-conventions", conv), [])
        self.assertTrue(conv["framework_detected"])
        self.assertEqual((conv["policies"]["write_policy"], conv["policies"]["commit_policy"]), ("ask_all", "ask"))
        self.assertEqual(conv["policies"]["rollback_strategy"], "stash_then_reset")
        self.assertEqual(conv["config"]["adr_dir"], "docs/architecture/decisions")
        self.assertEqual(conv["config"]["engine_name"], "StarForge")
        self.assertEqual(conv["config"]["build_cmd"], "cmake --build build")
        self.assertEqual(conv["config"]["performance"], {"target_fps": 60, "budgets.frame_ms": 16.6})
        self.assertEqual(conv["config"]["platforms"], ["windows", "linux"])
        self.assertIn("docs/agents/extra.md", conv["instruction_files"])
        self.assertEqual(conv["rules"], [{"file": ".claude/rules/engine-code.md", "paths": ["engine/**", "src/core/**"]}])
        self.assertEqual(conv["role_bindings"]["core-memory-and-cpp23"], "engine-programmer")
        self.assertEqual(conv["role_bindings"]["rendering-2d-and-3d"], "graphics-programmer")
        self.assertIsNone(conv["role_bindings"]["networking-and-multiplayer"])
        self.assertEqual(conv["review_roles"]["architecture"], "technical-director")
        self.assertEqual(conv["review_roles"]["qa"], "qa-lead")
        self.assertEqual(conv["policies"]["change_process"], {"kind": "proposal_dir", "path": "openspec/changes"})
        self.assertEqual(conv["policies"]["session_checkpoint"], "production/session-state/active.md")
        self.assertEqual(conv["definition_of_done"], {"file": "CLAUDE.md", "heading": "Definition of Done"})
        purposes = {s["name"]: s["purpose"] for s in conv["process_skills"]}
        self.assertEqual(purposes, {"architecture-decision": "adr", "code-review": "code_review"})
        roles = {r["name"]: r for r in conv["roles"]}
        self.assertEqual(roles["engine-programmer"]["model"], "sonnet")
        self.assertEqual(roles["engine-programmer"]["tools"], ["Read", "Write", "Edit"])

    def test_adr_numbering_continues_after_existing(self):
        make_host_framework(self.root)
        code, out, err = run_cli(["new-adr", "--root", str(self.root), "--title", "Pick a job system"])
        self.assertEqual(code, 0, err)
        info = json.loads(out)
        self.assertEqual(info["id"], "ADR-0008")
        self.assertTrue(info["path"].startswith("docs/architecture/decisions/ADR-0008-pick-a-job-system"))

    def test_empty_repo_defaults(self):
        conv = ac.discover_host(self.root)
        self.assertFalse(conv["framework_detected"])
        self.assertEqual(conv["config"]["automation_mode"], "unknown")
        self.assertEqual((conv["policies"]["write_policy"], conv["policies"]["commit_policy"]), ("auto", "auto"))
        self.assertEqual(conv["config"]["adr_dir"], ".engine/adr")
        self.assertEqual(conv["policies"]["change_process"], {"kind": "none", "path": None})
        self.assertEqual(ac.schema_errors("host-conventions", conv), [])

    def test_unknown_mode_with_no_commit_phrase_forces_ask(self):
        write(self.root / "AGENTS.md", "Rules:\n- Do not commit unless the user asks.\n")
        conv = ac.discover_host(self.root)
        self.assertEqual((conv["policies"]["write_policy"], conv["policies"]["commit_policy"]), ("auto", "ask"))

    def test_guided_autonomous_and_local_override(self):
        write(self.root / "project.yml", "modes:\n  automation: guided\n")
        conv = ac.discover_host(self.root)
        self.assertEqual((conv["policies"]["write_policy"], conv["policies"]["commit_policy"]), ("ask_major", "ask"))
        write(self.root / "project.local.yaml", "modes:\n  automation: autonomous\n")
        conv = ac.discover_host(self.root)
        self.assertEqual((conv["policies"]["write_policy"], conv["policies"]["commit_policy"]), ("auto", "auto"))

    def test_adr_dir_fallback_order(self):
        (self.root / "docs" / "adr").mkdir(parents=True)
        (self.root / "docs" / "architecture" / "adr").mkdir(parents=True)
        write(self.root / "docs" / "adr" / "0004-thing.md", "# 4\n\n## Status\n\nAccepted\n")
        conv = ac.discover_host(self.root)
        self.assertEqual(conv["config"]["adr_dir"], "docs/adr")
        self.assertEqual(conv["config"]["adr_glob"], "[0-9][0-9][0-9][0-9]-*.md")
        code, out, _ = run_cli(["new-adr", "--root", str(self.root), "--title", "Numeric style"])
        self.assertEqual(json.loads(out)["path"], "docs/adr/0005-numeric-style.md")


# ------------------------------------------------------------------------------------------------
class RoleScoringTests(unittest.TestCase):
    """Role bindings follow match strength, not alphabetical order (a real 77-role roster regressed)."""

    def _roles(self, specs):
        return [{"name": n, "description": d, "domains": ac.classify_domains(f"{n.replace('-', ' ')} {d}")}
                for n, d in specs]

    def test_implementer_beats_vendor_and_non_implementer(self):
        roles = self._roles([
            ("godot-shader-specialist", "Godot rendering customization and shaders"),
            ("graphics-features-engineer", "lighting, shadows, post-process rendering features"),
            ("engine-technical-writer", "documents the editor, gameplay scripting and tools"),
            ("scripting-runtime-engineer", "embeds the gameplay scripting runtime"),
            ("prototyper", "throwaway builds, test ideas fast"),
            ("qa-lead", "QA strategy, test plans, CI quality gates"),
            ("qa-tester", "runs QA test passes"),
            ("network-programmer", "netcode, bandwidth optimization"),
            ("performance-analyst", "profiling, performance budgets, optimization"),
        ])
        self.assertEqual(ac._best_role(roles, "rendering-2d-and-3d"), "graphics-features-engineer")
        self.assertEqual(ac._best_role(roles, "gameplay-scripting-and-editor"), "scripting-runtime-engineer")
        self.assertEqual(ac._best_role(roles, "verification-profiling-and-ci"), "qa-lead")
        self.assertEqual(ac._best_role(roles, "performance"), "performance-analyst")
        self.assertEqual(ac._best_role(roles, "qa"), "qa-lead")

    def test_engine_kind_word_is_not_a_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            write(root / "CMakeLists.txt", "cmake_minimum_required(VERSION 3.28)\nproject(Nebula VERSION 0.2.0 LANGUAGES CXX)\n")
            self.assertEqual(ac._engine_name(None, {"config": {"engine_name": "Custom"}}, root), "Nebula")
            self.assertEqual(ac._engine_name(None, {"config": {"engine_name": "Orbit"}}, root), "Orbit")
            self.assertEqual(ac._engine_name("Mine", {"config": {"engine_name": "Custom"}}, root), "Mine")

    def test_vendor_roles_allowed_on_vendor_host(self):
        roles = self._roles([("godot-shader-specialist", "Godot shader rendering, lighting and shadows")])
        self.assertEqual(ac._best_role(roles, "rendering-2d-and-3d", vendor_host=True), "godot-shader-specialist")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(ac._is_vendor_host(Path(tmp)))
            write(Path(tmp) / "project.godot", "[application]\n")
            self.assertTrue(ac._is_vendor_host(Path(tmp)))


class DiscoverProvidersTests(EnvCase):
    def make_skills(self):
        skills = self.tmp / "skills"
        write(skills / "mesh-forge" / "SKILL.md", "---\nname: mesh-forge\ndescription: Generate low-poly 3D model "
                                                  "meshes exported as glTF.\n---\n")
        write(skills / "noise-lab" / "SKILL.md", "---\nname: noise-lab\ndescription: Sound effects and foley "
                                                 "synthesis to WAV.\n---\n")
        write(skills / "surface-math" / "SKILL.md", "---\nname: surface-math\ndescription: Microfacet BRDF "
                                                    "derivations.\n---\n")
        write(skills / "doc-writer" / "SKILL.md", "---\nname: doc-writer\ndescription: Writes books.\n---\n")
        write(skills / "engine-builder" / "SKILL.md", "---\nname: engine-builder\ndescription: mesh texture "
                                                      "sound sprite.\n---\n")
        return skills

    def test_sibling_skills_and_fallbacks(self):
        skills = self.make_skills()
        code, out, err = run_cli(["discover-providers", "--root", str(self.root), "--skills-dir", str(skills)])
        self.assertEqual(code, 0, err)
        doc = json.loads(out)
        self.assertEqual(ac.schema_errors("content-providers", doc), [])
        mesh = doc["roles"]["mesh_3d"]["bindings"]
        self.assertEqual((mesh[0]["provider_id"], mesh[0]["kind"], mesh[0]["priority"]),
                         ("skill:mesh-forge", "sibling_skill", 80))
        self.assertFalse(mesh[0]["verified"])
        self.assertIn("keywords", mesh[0]["evidence"])
        self.assertEqual(doc["roles"]["audio_sfx"]["bindings"][0]["provider_id"], "skill:noise-lab")
        self.assertEqual(doc["roles"]["pbr_math"]["bindings"][0]["provider_id"], "skill:surface-math")
        for role in ac.ROLES:
            last = doc["roles"][role]["bindings"][-1]
            self.assertEqual(last["kind"], "procedural_fallback")
            ids = [b["provider_id"] for b in doc["roles"][role]["bindings"]]
            self.assertNotIn("skill:engine-builder", ids)
            self.assertNotIn("skill:doc-writer", ids)
        pbr_fb = doc["roles"]["pbr_math"]["bindings"][-1]
        self.assertEqual((pbr_fb["locator"], pbr_fb["formats_out"]), ("builtin:reference-formulas", ["reference_formula"]))
        self.assertEqual(doc["roles"]["mesh_3d"]["bindings"][-1]["locator"], "tools/asset-pipeline/procedural_assets.py")

    def test_mcp_cli_and_agent_role_priorities(self):
        make_host_framework(self.root)
        manifest = self.tmp / "mcp.json"
        manifest.write_text(json.dumps([{"server": "artbox", "tool": "paint_texture",
                                         "description": "Paint textures onto UV islands", "input_schema": {}}]))
        clis = self.tmp / "clis.json"
        clis.write_text(json.dumps(["sprite-tool", "missing-tool"]))
        host = FakeHost(tools={"sprite-tool": "/opt/bin/sprite-tool"},
                        outputs={("sprite-tool", "--help"): (0, "usage: sprite-tool pack sprite sheets", "")})
        code, out, err = run_cli(["discover-providers", "--root", str(self.root), "--skills-dir", str(self.tmp / "none"),
                                  "--mcp-manifest", str(manifest), "--cli-candidates", str(clis)], host)
        self.assertEqual(code, 0, err)
        doc = json.loads(out)
        tex = doc["roles"]["texture_paint_3d"]["bindings"]
        self.assertEqual([(b["kind"], b["priority"]) for b in tex],
                         [("mcp_tool", 70), ("agent_role", 50), ("procedural_fallback", 0)])
        self.assertEqual(doc["roles"]["sprite_2d"]["bindings"][0]["kind"], "cli")
        self.assertEqual(doc["roles"]["sprite_2d"]["bindings"][0]["priority"], 60)
        self.assertEqual(doc["roles"]["mesh_3d"]["bindings"][0]["provider_id"], "role:technical-artist")
        self.assertTrue(any(c[:2] == ["/opt/bin/sprite-tool", "--help"] for c in host.calls))

    def test_knowledge_skills_with_weak_words_only_do_not_bind(self):
        skills = self.tmp / "skills2"
        write(skills / "arch-guide" / "SKILL.md", "---\nname: arch-guide\ndescription: Threat modeling and data "
                                                 "modeling for architecture.\n---\n")
        write(skills / "render-lore" / "SKILL.md", "---\nname: render-lore\ndescription: Rendering theory incl. "
                                                  "glTF metallic-roughness and virtual texturing.\n---\n")
        doc = ac.discover_providers(self.root, FakeHost(), [str(skills)], conventions=ac.discover_host(self.root))
        for role in ac.ROLES:
            self.assertEqual([b["kind"] for b in doc["roles"][role]["bindings"]], ["procedural_fallback"], role)

    def test_bad_manifest_is_usage_error(self):
        bad = self.tmp / "bad.json"
        bad.write_text('{"server": "x"}')
        code, _, err = run_cli(["discover-providers", "--root", str(self.root), "--mcp-manifest", str(bad),
                                "--skills-dir", str(self.tmp / "none")])
        self.assertEqual(code, 2)
        self.assertIn("must be a JSON list", err)


# ------------------------------------------------------------------------------------------------
class InferScenarioTests(unittest.TestCase):
    def infer(self, prompt, *extra):
        code, out, err = run_cli(["infer", "--prompt", prompt, *extra])
        self.assertEqual(code, 0, err)
        doc = json.loads(out)
        self.assertEqual(ac.schema_errors("profile", doc["profile"]), [])
        self.assertEqual(ac.schema_errors("milestones", doc["milestones"]), [])
        return doc["profile"], doc["milestones"]["milestones"]

    @staticmethod
    def ids(ms):
        return [m["id"] for m in ms]

    @staticmethod
    def bps(ms):
        return {b for m in ms for b in m["required_blueprints"]}

    def test_scenario_1_bullet_hell(self):
        p, ms = self.infer("2D bullet hell roguelike, solo dev, 12 months")
        self.assertEqual((p["genre"], p["scale_tier"], p["xr_mode"], p["xr_targets"], p["determinism"],
                          p["world_scale"], p["scope_assessment"]["verdict"]),
                         ("2d_bullet_hell_roguelike", "tier1_indie", "none", [], "replay_same_binary", "bounded_fp32",
                          "proceed"))
        self.assertEqual(self.ids(ms), ["M0", "M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M10", "M_FINAL"])
        self.assertNotIn("animation-2d-and-3d", self.bps(ms))
        self.assertNotIn("jobs-and-threading", self.bps(ms))  # catalog: single-threaded tier1 2D
        self.assertIn("audio-and-spatial-dsp", self.bps(ms))
        metrics = {c["metric"]: c for c in p["vertical_slice"]["acceptance"]}
        self.assertEqual(metrics["simultaneous_bullets"]["value"], 5000)
        self.assertEqual(metrics["frame_time_p99"]["value"], 16.67)
        self.assertEqual(ms[0]["gates"], ["configure", "build", "unit", "sanitizers", "replay", "asset_lint", "visual"])
        self.assertEqual(ms[0]["owner_skill"], "engine-architect")

    def test_scenario_2_rollback_fighter(self):
        p, ms = self.infer("2D rollback fighting game with online netcode, 3 devs, 18 months")
        self.assertEqual((p["genre"], p["scale_tier"], p["determinism"], p["xr_mode"], p["world_scale"],
                          p["scope_assessment"]["verdict"]),
                         ("2d_rollback_fighter", "tier1_indie", "lockstep_cross_platform", "none", "bounded_fp32",
                          "proceed"))
        self.assertEqual(len(ms), 13)
        for bp in ("networking-and-multiplayer", "audio-and-spatial-dsp", "ui-text-and-hud"):
            self.assertIn(bp, self.bps(ms))
        self.assertEqual(p["subsystems"]["networking"]["choice"].split(" (")[0], "rollback 8 frames")
        metrics = {c["metric"]: c["value"] for c in p["vertical_slice"]["acceptance"]}
        self.assertEqual((metrics["rollback_window_frames"], metrics["desyncs_over_100000_ticks"]), (8, 0))
        self.assertEqual(p["scope_assessment"]["team_size"], 3)

    def test_scenario_3_rts(self):
        p, ms = self.infer("RTS with 10,000 units and deterministic lockstep multiplayer, team of 8, 24 months")
        self.assertEqual((p["genre"], p["scale_tier"], p["determinism"], p["xr_mode"], p["world_scale"],
                          p["scope_assessment"]["verdict"]),
                         ("3d_rts_mass_units", "tier2_aa", "lockstep_cross_platform", "none", "bounded_fp32", "proceed"))
        self.assertEqual(len(ms), 14)
        for bp in ("navigation-ai-and-crowds", "networking-and-multiplayer", "frame-graph-and-gpu-driven",
                   "jobs-and-threading", "world-ecs-and-lwc"):
            self.assertIn(bp, self.bps(ms))
        self.assertEqual(p["performance"]["sim_tick_hz"], 30)
        self.assertTrue(p["subsystems"]["ecs"]["choice"].startswith("custom 16 KB-chunk"))

    def test_scenario_4_open_world_solo(self):
        p, ms = self.infer("AAA open world RPG for current-gen consoles, solo developer")
        self.assertEqual((p["genre"], p["scale_tier"], p["world_scale"], p["determinism"], p["xr_mode"],
                          p["scope_assessment"]["verdict"]),
                         ("3d_open_world_rpg", "tier3_aaa", "large_world_64bit", "none", "none", "use_existing_engine"))
        self.assertIn("ps5", p["target_platforms"])
        self.assertIn("xbox_series", p["target_platforms"])
        self.assertIn("gameplay-scripting-and-editor", self.bps(ms))
        world = next(m for m in ms if "world-ecs-and-lwc" in m["required_blueprints"])
        self.assertIn("64-bit", world["goal"])
        self.assertEqual(len(ms), 14)

    def test_scenario_5_vr_standalone_and_pcvr(self):
        p, ms = self.infer("VR physics action game for standalone Quest and PCVR, 5 devs, 12 months")
        self.assertEqual((p["genre"], p["xr_mode"], p["xr_targets"], p["determinism"], p["world_scale"],
                          p["scope_assessment"]["verdict"]),
                         ("vr_physics_action", "standalone_mobile_openxr", ["pcvr_openxr", "standalone_mobile_openxr"],
                          "replay_same_binary", "bounded_fp32", "proceed"))
        self.assertEqual(p["target_platforms"], ["windows_x64", "linux_x64", "standalone_xr_android"])
        self.assertEqual(p["performance"]["frame_budget_ms"], 11.11)
        self.assertIn("xr_stereo", ms[0]["gates"])
        self.assertIn("xr_stereo", ms[-1]["gates"])
        self.assertIn("null_xr", p["verification_backends"])
        self.assertEqual(len(ms), 12)
        for bp in ("animation-2d-and-3d", "audio-and-spatial-dsp", "ui-text-and-hud"):
            self.assertIn(bp, self.bps(ms))

    def test_scenario_6_mmo_pushback(self):
        p, ms = self.infer("MMORPG with server meshing and a persistent world, team of 4, 36 months")
        self.assertEqual((p["genre"], p["scale_tier"], p["world_scale"], p["determinism"], p["xr_mode"],
                          p["scope_assessment"]["verdict"]),
                         ("mmo_online_world", "tier3_aaa", "large_world_64bit", "none", "none", "use_existing_engine"))
        self.assertIn("networking-and-multiplayer", self.bps(ms))
        self.assertEqual(ms[-1]["id"], "M_FINAL")

    def test_hybrid_flat_and_vr(self):
        p, _ = self.infer("racing game with flat and VR modes")
        self.assertEqual((p["genre"], p["xr_mode"], p["xr_targets"]),
                         ("racing_sim", "hybrid_flat_and_vr", ["hybrid_flat_and_vr"]))
        self.assertEqual(p["performance"]["target_fps"], 90)

    def test_frame_budget_formula_and_fps_override(self):
        p, _ = self.infer("arena shooter at 120 fps, 6 devs")
        self.assertEqual(p["performance"]["target_fps"], 120)
        self.assertEqual(p["performance"]["frame_budget_ms"], round(1000 / 120, 2))

    def test_team_and_months_flags_override_prompt(self):
        p, _ = self.infer("open world rpg, team of 3", "--team-size", "40", "--months", "48")
        self.assertEqual(p["scope_assessment"]["team_size"], 40)
        self.assertEqual(p["scope_assessment"]["verdict"], "proceed")
        p, _ = self.infer("open world rpg, 12 devs, 2 years")
        self.assertEqual((p["scope_assessment"]["team_size"], p["scope_assessment"]["timeline_months"]), (12, 24.0))
        self.assertEqual(p["scope_assessment"]["verdict"], "reduce_scope")

    def test_requested_features_force_existing_engine(self):
        p, _ = self.infer("third-person action adventure with nanite, ReSTIR and server meshing, 5 devs, 12 months")
        self.assertEqual(p["genre"], "3d_action_adventure")
        self.assertEqual(p["scope_assessment"]["verdict"], "use_existing_engine")

    def test_platform_keywords(self):
        p, _ = self.infer("puzzle game for console, switch and mobile")
        self.assertEqual(p["target_platforms"], ["windows_x64", "linux_x64", "ios_arm64", "android_arm64", "ps5",
                                                 "xbox_series", "switch2"])
        p, _ = self.infer("puzzle game", "--platforms", "web_wasm")
        self.assertEqual(p["target_platforms"], ["web_wasm"])

    def test_infer_negative_paths(self):
        self.assertEqual(run_cli(["infer", "--prompt", "x", "--genre", "nope"])[0], 2)
        self.assertEqual(run_cli(["infer", "--prompt", "  "])[0], 2)
        self.assertEqual(run_cli(["infer", "--prompt", "puzzle", "--platforms", "amiga"])[0], 2)

    def test_infer_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.getcwd()
            os.chdir(tmp)
            try:
                self.assertEqual(run_cli(["infer", "--prompt", "platformer"])[0], 0)
            finally:
                os.chdir(old)
            self.assertEqual(os.listdir(tmp), [])


# ------------------------------------------------------------------------------------------------
class InitTests(EnvCase):
    def test_engine_slug_is_vcpkg_safe(self):
        self.assertEqual(ac.engine_slug("Star_Forge 2"), "star-forge-2")
        self.assertEqual(ac.sanitize_engine_name("9 lives!"), "Engine9_lives")

    def test_init_greenfield_writes_contract_and_skeleton(self):
        summary = self.init()
        self.assertTrue(summary["validate"]["ok"], summary)
        for name in ("profile.json", "milestones.json", "host-capabilities.json", "host-conventions.json",
                     "content-providers.json", "progress.md"):
            self.assertTrue((self.root / ".engine" / name).is_file(), name)
        adrs = sorted(p.name for p in (self.root / ".engine" / "adr").glob("*.md"))
        self.assertEqual(len(adrs), 15)
        self.assertTrue(adrs[0].startswith("ADR-0001-adopt-the-engine-contract"))
        cm = (self.root / "CMakeLists.txt").read_text()
        self.assertIn("project(repo CXX)", cm)
        self.assertIn("# engine: repo", cm)
        self.assertTrue(os.access(self.root / "scripts" / "verify.py", os.X_OK))
        self.assertEqual((self.root / "tests" / "golden" / "m0_reference.ppm").read_bytes()[-3:], b"\x00\x00\x00")
        adr_text = (self.root / ".engine" / "adr" / adrs[1]).read_text()
        for section in ("## Status", "## Context", "## Decision", "## Consequences", "## Fallback ladder",
                        "## Performance Impact", "## Platform Compatibility", "## Verification",
                        "## Alternatives Considered"):
            self.assertIn(section, adr_text)
        self.assertNotIn("{{", adr_text)
        progress = (self.root / ".engine" / "progress.md").read_text()
        self.assertIn(f"## {FIXED_UTC} engine-architect M0 init", progress)

    def test_init_refuses_existing_profile_and_respects_existing_files(self):
        self.init()
        self.init("2D platformer", expect=2)
        (self.root / "CMakeLists.txt").write_text("user edit\n")
        summary = self.init("2D platformer", "--force", "--name", "Forge")
        self.assertTrue(summary["validate"]["ok"], summary)
        self.assertIn("project(forge CXX)", (self.root / "CMakeLists.txt").read_text())
        self.assertEqual(self.load("profile.json")["engine_name"], "Forge")

    def test_init_without_force_never_overwrites_skeleton_files(self):
        write(self.root / "CMakeLists.txt", "mine\n")
        summary = self.init("2D platformer", "--name", "Forge")
        self.assertEqual((self.root / "CMakeLists.txt").read_text(), "mine\n")
        self.assertIn("CMakeLists.txt", summary["skeleton"]["skipped_existing"])

    def test_init_honours_host_conventions(self):
        make_host_framework(self.root)
        summary = self.init("2D platformer, solo")
        self.assertTrue(summary["validate"]["ok"], summary)
        self.assertEqual(summary["adr_dir"], "docs/architecture/decisions")
        self.assertEqual(summary["adrs"][0], "ADR-0008")
        self.assertEqual(summary["engine_name"], "StarForge")
        self.assertEqual(summary["policies"], {"write_policy": "ask_all", "commit_policy": "ask"})
        self.assertTrue((self.root / "docs/architecture/decisions/ADR-0008-adopt-the-engine-contract-and-milestone-loop.md").is_file())
        self.assertFalse((self.root / ".engine" / "adr").exists())
        ms = self.load("milestones.json")["milestones"]
        self.assertTrue(any("Definition of Done" in d for d in ms[-1]["deliverables"]))
        self.assertEqual(self.load("profile.json")["subsystems"]["platform_layer"]["adr"], "ADR-0009")
        self.assertFalse(any("code_root" in w for w in summary["warnings"]))

    def test_init_force_reuses_unchanged_adrs(self):
        self.init("2D platformer")
        first = sorted(p.name for p in (self.root / ".engine" / "adr").glob("*.md"))
        self.init("2D platformer", "--force")
        self.assertEqual(sorted(p.name for p in (self.root / ".engine" / "adr").glob("*.md")), first)
        self.init("third-person action adventure, 6 devs", "--force")
        texts = [p.read_text() for p in (self.root / ".engine" / "adr").glob("*.md")]
        self.assertTrue(any("Superseded by ADR-" in t for t in texts))
        self.assertEqual(run_cli(["validate", "--root", str(self.root)])[0], 0)

    def test_co_architect_two_stage(self):
        summary = self.init("AAA open world RPG, solo", "--mode", "co_architect")
        self.assertEqual(summary["stage"], "gate_questions")
        self.assertEqual(summary["scope_verdict"], "use_existing_engine")
        self.assertTrue((self.root / ".engine" / "profile.json").is_file())
        self.assertFalse((self.root / ".engine" / "milestones.json").exists())
        self.assertFalse((self.root / "CMakeLists.txt").exists())
        summary = self.init("open world RPG with a reduced slice", "--mode", "co_architect", "--team-size", "35")
        self.assertEqual(summary["stage"], "complete")
        self.assertTrue(summary["validate"]["ok"], summary)
        self.assertTrue((self.root / "CMakeLists.txt").exists())
        self.assertEqual(self.load("profile.json")["mode"], "co_architect")

    def test_no_skeleton_flag(self):
        summary = self.init("puzzle game", "--no-skeleton")
        self.assertEqual(summary["skeleton"]["copied"], 0)
        self.assertFalse((self.root / "CMakeLists.txt").exists())

    def test_real_skeleton_copy_when_present(self):
        real = ac.SKELETON_DIR
        if not ((real / "CMakeLists.txt").is_file() and (real / "scripts" / "verify.py").is_file()):
            self.skipTest("real m0_skeleton not complete yet (needs CMakeLists.txt and scripts/verify.py)")
        os.environ["ARCHITECT_CTL_SKELETON_DIR"] = str(real)
        self.init("2D platformer", "--name", "Probe")
        self.assertTrue((self.root / "CMakeLists.txt").is_file())
        self.assertTrue((self.root / "scripts" / "verify.py").is_file())
        for path in self.root.rglob("*"):
            if path.is_file() and path.suffix in (".txt", ".py", ".json", ".cmake", ".h", ".cpp"):
                self.assertNotIn("__ENGINE_NAME__", path.read_text(errors="replace"), str(path))


# ------------------------------------------------------------------------------------------------
class ScopeGateTests(EnvCase):
    PROMPT = "MMO with Nanite-style virtual geometry, ReSTIR GI and server meshing, solo developer, 12 months"

    def test_autonomous_init_refuses_rejected_scope_and_writes_nothing(self):
        code, out, err = run_cli(["init", "--root", str(self.root), "--prompt", self.PROMPT], linux_host())
        self.assertEqual(code, 3, out + err)
        self.assertEqual(json.loads(out)["scope_verdict"], "use_existing_engine")
        self.assertFalse((self.root / ".engine").exists())

    def test_accept_scope_risk_and_co_architect_proceed(self):
        self.init(self.PROMPT, "--accept-scope-risk", "--no-skeleton")
        self.assertEqual(self.load("profile.json")["scope_assessment"]["verdict"], "use_existing_engine")
        shutil.rmtree(self.root / ".engine")
        summary = self.init(self.PROMPT, "--mode", "co_architect", "--no-skeleton")
        self.assertEqual(summary["stage"], "gate_questions")


class AdoptTests(EnvCase):
    def make_legacy(self):
        r = self.root
        write(r / "CMakeLists.txt", "cmake_minimum_required(VERSION 3.20)\nset(CMAKE_CXX_STANDARD 20)\n"
                                    "include(FetchContent)\nFetchContent_Declare(fmt GIT_REPOSITORY x)\n"
                                    "add_compile_options(-Wall)\n")
        write(r / "vcpkg.json", json.dumps({"name": "legacy", "dependencies": ["sdl3", {"name": "entt"}]}))
        write(r / ".gitmodules", "[submodule \"jolt\"]\n\tpath = external/JoltPhysics\n\turl = x\n")
        write(r / "engine" / "core" / "log.cpp", "#include \"renderer/draw.h\"\n#ifdef _WIN32\n#include <windows.h>\n"
                                                 "#endif\n#include <entt/entt.hpp>\n")
        write(r / "engine" / "renderer" / "draw.h", "#pragma once\n#include <vulkan/vulkan.h>\n#include \"core/log.h\"\n")
        write(r / "engine" / "platform" / "win.cpp", "#if defined(_WIN32)\n#include <SDL3/SDL.h>\n#endif\n")
        write(r / "external" / "JoltPhysics" / "Jolt.h", "#ifdef _MSC_VER\n#endif\n")
        write(r / "tests" / "core_test.cpp", "#include <gtest/gtest.h>\n")
        write(r / "scripts" / "verify.py", "print('host verify')\n")
        write(r / "CLAUDE.md", "# Legacy\n")
        write(r / ".claude" / "agents" / "dev.md", "---\nname: dev\ndescription: gameplay programmer\n---\n")
        write(r / "docs" / "adr" / "ADR-0002-legacy.md", "# ADR-0002\n\n## Status\n\nAccepted\n")
        (r / "binary.bin").write_bytes(bytes(range(256)))

    def test_adopt_never_modifies_existing_files(self):
        self.make_legacy()
        before = tree_hashes(self.root)
        code, out, err = run_cli(["adopt", "--root", str(self.root), "--prompt", "third-person action adventure"],
                                 linux_host())
        self.assertEqual(code, 0, out + err)
        after = tree_hashes(self.root)
        for path, digest in before.items():
            self.assertEqual(after.get(path), digest, path)
        summary = json.loads(out)
        self.assertTrue(summary["validate"]["ok"], summary)
        self.assertEqual(summary["verify_script"], "scripts/engine_verify.py")
        self.assertEqual(summary["adr"], "ADR-0003")
        self.assertIn("ENGINE = 'repo'", (self.root / "scripts" / "engine_verify.py").read_text())
        self.assertFalse((self.root / "engine" / "core" / "include").exists())

    def test_adopt_scan_profile_and_milestones(self):
        self.make_legacy()
        run_cli(["adopt", "--root", str(self.root), "--prompt", "third-person action adventure"], linux_host())
        scan = self.load("brownfield-scan.json")
        self.assertEqual(scan["build_systems"], ["cmake"])
        self.assertEqual(scan["cxx_standard"]["max"], 20)
        self.assertEqual(scan["dependencies"]["vcpkg"], ["sdl3", "entt"])
        self.assertEqual(scan["dependencies"]["fetchcontent"], ["fmt"])
        self.assertEqual(scan["dependencies"]["submodules"], ["external/JoltPhysics"])
        self.assertEqual(scan["platform_ifdef_leaks"]["count"], 1)
        self.assertEqual(scan["layering"]["upward_includes"], 1)
        self.assertEqual(scan["modules"], ["core", "platform", "renderer"])
        self.assertEqual(scan["third_party_libs"], {"entt": 1, "googletest": 1, "sdl3": 1, "vulkan": 1})
        self.assertEqual(scan["test_dirs"], ["tests"])
        profile = self.load("profile.json")
        self.assertEqual(profile["origin"], "brownfield")
        self.assertEqual(profile["brownfield"]["baseline"]["platform_ifdef_leaks"], 1)
        self.assertEqual(profile["brownfield"]["protected_paths"], ["external/", ".claude/", "CLAUDE.md"])
        self.assertTrue(profile["subsystems"]["ecs"]["choice"].startswith("inherited: entt"))
        ms = self.load("milestones.json")["milestones"]
        self.assertEqual((ms[0]["title"], ms[0]["gates"]), ("Adoption harness", ["configure", "build", "unit", "ratchet"]))
        self.assertEqual(ms[0]["headless_check_cmd"], "python3 scripts/engine_verify.py --milestone M0")
        self.assertTrue(all("ratchet" in m["gates"] for m in ms))
        adr = (self.root / "docs" / "adr" / "ADR-0003-adopt-existing-architecture-as-baseline.md").read_text()
        self.assertIn("Accepted (inherited)", adr)
        self.assertIn("authoritative", adr)

    def test_adopt_without_skeleton_verify_and_rescan(self):
        self.make_legacy()
        (self.root / "scripts" / "verify.py").unlink()
        shutil.rmtree(self.skel / "scripts")
        code, out, _ = run_cli(["adopt", "--root", str(self.root), "--prompt", "platformer"], linux_host())
        self.assertEqual(code, 0)
        summary = json.loads(out)
        self.assertTrue(any("gen-verify" in w for w in summary["warnings"]))
        self.assertTrue(summary["validate"]["ok"], summary)
        profile_before = (self.root / ".engine" / "profile.json").read_bytes()
        code, out, _ = run_cli(["adopt", "--root", str(self.root), "--prompt", "platformer"], linux_host())
        self.assertEqual((code, json.loads(out)["rescanned"]), (0, True))
        self.assertEqual((self.root / ".engine" / "profile.json").read_bytes(), profile_before)

    def test_adopt_missing_root(self):
        self.assertEqual(run_cli(["adopt", "--root", str(self.tmp / "nope"), "--prompt", "x"])[0], 2)


# ------------------------------------------------------------------------------------------------
class ValidateTests(EnvCase):
    def test_validate_detects_semantic_violations(self):
        self.init("2D rollback fighting game, 2 devs")
        mpath = self.root / ".engine" / "milestones.json"
        mdoc = json.loads(mpath.read_text())
        ms = mdoc["milestones"]
        ms[1]["depends_on"] = ["M2"]
        ms[2]["depends_on"] = ["M1"]
        for m in ms:
            m["gates"] = [g for g in m["gates"] if g != "replay"] or ["unit"]
        ms.append(ms.pop(ms.index(ms[-1])))
        ms.insert(0, ms.pop())
        mdoc["engine_name"] = "Other"
        mpath.write_text(json.dumps(mdoc))
        ppath = self.root / ".engine" / "profile.json"
        prof = json.loads(ppath.read_text())
        prof["xr_targets"] = ["pcvr_openxr"]
        ppath.write_text(json.dumps(prof))
        cpath = self.root / ".engine" / "content-providers.json"
        cp = json.loads(cpath.read_text())
        cp["roles"]["mesh_3d"]["bindings"][-1]["kind"] = "cli"
        cpath.write_text(json.dumps(cp))
        code, out, _ = run_cli(["validate", "--root", str(self.root)])
        self.assertEqual(code, 1)
        joined = "\n".join(json.loads(out)["errors"])
        for needle in ("cycle", "M0 must be the first", "replay", "xr_mode", "procedural_fallback", "engine_name",
                       "M_FINAL must be last"):
            self.assertIn(needle, joined)

    def test_validate_policy_consistency_and_missing_adr(self):
        make_host_framework(self.root)
        self.init("platformer")
        cpath = self.root / ".engine" / "host-conventions.json"
        conv = json.loads(cpath.read_text())
        conv["policies"]["commit_policy"] = "auto"
        conv["role_bindings"]["ui-text-and-hud"] = "ghost"
        cpath.write_text(json.dumps(conv))
        next(iter((self.root / "docs/architecture/decisions").glob("ADR-0009-*.md"))).unlink()
        code, out, _ = run_cli(["validate", "--root", str(self.root)])
        joined = "\n".join(json.loads(out)["errors"])
        self.assertEqual(code, 1)
        self.assertIn("commit_policy must be ask", joined)
        self.assertIn("unknown role 'ghost'", joined)
        self.assertIn("ADR-0009", joined)

    def test_validate_without_engine_dir(self):
        self.assertEqual(run_cli(["validate", "--root", str(self.root)])[0], 2)


# ------------------------------------------------------------------------------------------------
class AdrTests(EnvCase):
    def test_supersede_edits_only_status_line(self):
        make_host_framework(self.root)
        old = self.root / "docs/architecture/decisions/ADR-0007-use-sdl3.md"
        old_lines = old.read_text().splitlines()
        code, out, err = run_cli(["new-adr", "--root", str(self.root), "--title", "Use SDL_GPU", "--status",
                                  "Accepted", "--supersedes", "ADR-0007", "--fallback", "native PAL"])
        self.assertEqual(code, 0, err)
        new_lines = old.read_text().splitlines()
        diff = [(a, b) for a, b in zip(old_lines, new_lines) if a != b]
        self.assertEqual(diff, [("Accepted", "Superseded by ADR-0008")])
        self.assertEqual(len(old_lines), len(new_lines))
        text = (self.root / json.loads(out)["path"]).read_text()
        self.assertIn("## Supersedes\n\nADR-0007", text)
        self.assertIn("rung 1: native PAL", text)

    def test_supersede_inline_status_format(self):
        make_host_framework(self.root)
        run_cli(["new-adr", "--root", str(self.root), "--title", "Replace", "--supersedes", "ADR-0003"])
        self.assertIn("Status: Superseded by ADR-0008",
                      (self.root / "docs/architecture/decisions/ADR-0003-old.md").read_text())

    def test_supersede_unknown_adr_is_usage_error(self):
        code, _, err = run_cli(["new-adr", "--root", str(self.root), "--title", "x", "--supersedes", "ADR-0042"])
        self.assertEqual(code, 2)
        self.assertIn("not found", err)
        self.assertEqual(list((self.root).rglob("ADR-*.md")), [])


# ------------------------------------------------------------------------------------------------
class ExtendTests(EnvCase):
    def test_extend_inserts_before_pending_final(self):
        self.init("2D platformer, solo")
        code, out, err = run_cli(["extend", "--root", str(self.root), "--feature", "online co-op netcode"])
        self.assertEqual(code, 0, err)
        res = json.loads(out)
        self.assertEqual(res["blueprints"], ["networking-and-multiplayer"])
        ms = self.load("milestones.json")["milestones"]
        ids = [m["id"] for m in ms]
        new = res["milestones"][0]
        self.assertEqual(ids[-2:], [new, "M_FINAL"])
        self.assertIn(new, ms[-1]["depends_on"])
        self.assertIn("tsan", ms[-1]["gates"])
        self.assertEqual(ms[-2]["status"], "pending")
        self.assertEqual(run_cli(["validate", "--root", str(self.root)])[0], 0)

    def test_extend_after_done_final_appends_without_new_final(self):
        self.init("2D platformer, solo")
        mpath = self.root / ".engine" / "milestones.json"
        mdoc = json.loads(mpath.read_text())
        mdoc["milestones"][-1]["status"] = "done"
        mpath.write_text(json.dumps(mdoc))
        code, out, _ = run_cli(["extend", "--root", str(self.root), "--feature", "audio occlusion",
                                "--blueprints", "audio-and-spatial-dsp", "--capabilities", "audio_sfx"])
        self.assertEqual(code, 0)
        run_cli(["extend", "--root", str(self.root), "--feature", "HUD minimap", "--blueprints", "ui-text-and-hud"])
        ms = self.load("milestones.json")["milestones"]
        ids = [m["id"] for m in ms]
        self.assertEqual(ids.count("M_FINAL"), 1)
        first, second = ids[-2], ids[-1]
        self.assertEqual(ids[-3], "M_FINAL")
        self.assertEqual(int(second[1:]), int(first[1:]) + 1)
        self.assertEqual(ms[-2]["depends_on"], ["M_FINAL"])
        self.assertEqual(ms[-1]["depends_on"], [first])
        self.assertIn("asset_lint", ms[-2]["gates"])
        self.assertEqual(run_cli(["validate", "--root", str(self.root)])[0], 0)

    def test_extend_with_host_proposal_process_and_approve(self):
        make_host_framework(self.root)
        self.init("2D platformer")
        code, out, _ = run_cli(["extend", "--root", str(self.root), "--feature", "Replay viewer",
                                "--blueprints", "gameplay-scripting-and-editor"])
        self.assertEqual(code, 0)
        res = json.loads(out)
        self.assertEqual(res["status"], "blocked")
        self.assertTrue((self.root / ".engine" / "proposals" / "replay-viewer.md").is_file())
        self.assertNotIn("adr", res)
        ms = {m["id"]: m for m in self.load("milestones.json")["milestones"]}
        self.assertEqual(ms[res["milestones"][0]]["status"], "blocked")
        code, out, _ = run_cli(["extend", "--root", str(self.root), "--approve", "replay-viewer"])
        self.assertEqual(code, 0)
        approved = json.loads(out)
        self.assertEqual(approved["unblocked"], res["milestones"])
        ms = {m["id"]: m for m in self.load("milestones.json")["milestones"]}
        self.assertEqual(ms[res["milestones"][0]]["status"], "pending")
        self.assertEqual(run_cli(["extend", "--root", str(self.root), "--approve", "replay-viewer"])[0], 2)
        self.assertEqual(run_cli(["validate", "--root", str(self.root)])[0], 0)

    def test_extend_negative_paths(self):
        self.init("2D platformer")
        self.assertEqual(run_cli(["extend", "--root", str(self.root), "--feature", "x", "--blueprints", "bogus"])[0], 2)
        self.assertEqual(run_cli(["extend", "--root", str(self.root), "--feature", "qwerty zxcv"])[0], 2)
        self.assertEqual(run_cli(["extend", "--root", str(self.root)])[0], 2)


# ------------------------------------------------------------------------------------------------
class EscalateTests(EnvCase):
    def escalation(self, mid):
        write(self.root / ".engine" / "escalations" / f"{mid}.json",
              json.dumps({"milestone": mid, "reason": "gpu_validation failed 3 times"}))

    def test_ladder_steps_to_exhaustion(self):
        self.init("RTS with 10000 units, team of 12, 24 months")
        profile = self.load("profile.json")
        first_adr = profile["subsystems"]["gpu_api"]["adr"]
        self.escalation("M1")
        code, out, err = run_cli(["escalate", "--root", str(self.root), "--milestone", "M1"])
        self.assertEqual(code, 0, err)
        r1 = json.loads(out)
        self.assertEqual((r1["from"], r1["to"], r1["superseded"]),
                         (ac.LADDERS["hal-rhi-and-shaders"][0], "SDL_GPU", first_adr))
        m1 = self.load("milestones.json")["milestones"][1]
        self.assertEqual((m1["status"], m1["attempts"], m1["fallback_option"]),
                         ("pending", 0, ac.LADDERS["hal-rhi-and-shaders"][2]))
        self.assertEqual(self.load("profile.json")["subsystems"]["gpu_api"]["adr"], r1["adr"])
        old_adr = ac.find_adr(self.root, first_adr, self.load("host-conventions.json"))
        self.assertIn(f"Superseded by {r1['adr']}", old_adr.read_text())
        self.assertFalse((self.root / ".engine" / "escalations" / "M1.json").exists())
        self.escalation("M1")
        code, out, _ = run_cli(["escalate", "--root", str(self.root), "--milestone", "M1"])
        r2 = json.loads(out)
        self.assertEqual((code, r2["superseded"]), (0, r1["adr"]))
        self.assertIn("exhausted", r2["fallback_option"])
        self.assertEqual(run_cli(["validate", "--root", str(self.root)])[0], 0)
        self.escalation("M1")
        code, out, err = run_cli(["escalate", "--root", str(self.root), "--milestone", "M1"])
        self.assertEqual(code, 3)
        self.assertIn("co_architect", err)
        m1 = self.load("milestones.json")["milestones"][1]
        self.assertEqual((m1["status"], len(m1["fallback_history"])), ("blocked", 2))

    def test_escalation_starts_at_the_chosen_rung(self):
        self.init("third-person action adventure, 6 devs")
        m1 = self.load("milestones.json")["milestones"][1]
        self.assertEqual(m1["fallback_option"], ac.LADDERS["hal-rhi-and-shaders"][2])
        self.escalation("M1")
        code, out, _ = run_cli(["escalate", "--root", str(self.root), "--milestone", "M1"])
        self.assertEqual((code, json.loads(out)["from"]), (0, "SDL_GPU"))
        self.escalation("M1")
        self.assertEqual(run_cli(["escalate", "--root", str(self.root), "--milestone", "M1"])[0], 3)

    def test_escalate_without_file_or_ladder(self):
        self.init("2D platformer")
        self.assertEqual(run_cli(["escalate", "--root", str(self.root), "--milestone", "M1"])[0], 2)
        self.escalation("M0")
        self.assertEqual(run_cli(["escalate", "--root", str(self.root), "--milestone", "M0"])[0], 3)
        self.escalation("M99")
        self.assertEqual(run_cli(["escalate", "--root", str(self.root), "--milestone", "M99"])[0], 2)


# ------------------------------------------------------------------------------------------------
class GenVerifyTests(EnvCase):
    def test_gen_verify_rewrites_and_fails_without_skeleton(self):
        self.init("2D platformer", "--name", "Forge")
        (self.root / "scripts" / "verify.py").write_text("stale\n")
        code, out, _ = run_cli(["gen-verify", "--root", str(self.root)])
        self.assertEqual((code, json.loads(out)["written"]), (0, ["scripts/verify.py"]))
        self.assertIn("ENGINE = 'Forge'", (self.root / "scripts" / "verify.py").read_text())
        os.environ["ARCHITECT_CTL_SKELETON_DIR"] = str(self.tmp / "missing")
        self.assertEqual(run_cli(["gen-verify", "--root", str(self.root)])[0], 2)


# ------------------------------------------------------------------------------------------------
@unittest.skipUnless(shutil.which("git"), "git not installed")
class RecordM0Tests(EnvCase):
    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=True).stdout.strip()

    def prepare(self, framework=False, gates_ok=True):
        if framework:
            make_host_framework(self.root)
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Test")
        self.git("config", "commit.gpgsign", "false")
        self.init("2D platformer")
        gates = self.load("milestones.json")["milestones"][0]["gates"]
        if not gates_ok:
            gates = gates[:-1]
        write(self.root / ".engine" / "evidence" / "M0.json", json.dumps({
            "commit": "abcdef1", "utc": FIXED_UTC, "tests_passed": 12, "tests_failed": 0,
            "gpu_validation_errors": 0, "sanitizer_errors": 0, "gates_passed": gates}))

    def test_ask_policy_requires_approval(self):
        self.prepare(framework=True)
        code, _, err = run_cli(["record-m0", "--root", str(self.root)], linux_host())
        self.assertEqual(code, 1)
        self.assertIn("commit approval required", err)
        self.assertEqual(subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True).returncode, 128)
        self.assertEqual(self.load("milestones.json")["milestones"][0]["status"], "pending")
        code, out, err = run_cli(["record-m0", "--root", str(self.root), "--commit-approved"], linux_host())
        self.assertEqual(code, 0, err)
        sha = json.loads(out)["commit"]
        log = self.git("log", "--format=%s")
        self.assertEqual(log.splitlines(), ["M0: record evidence (engine-architect)", "M0: walking skeleton (engine-architect)"])
        self.assertEqual(self.git("rev-parse", "--short", "HEAD~1"), sha)
        m0 = self.load("milestones.json")["milestones"][0]
        self.assertEqual((m0["status"], m0["evidence"]["commit"]), ("done", sha))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_auto_policy_commits_and_incomplete_evidence_fails(self):
        self.prepare(gates_ok=False)
        code, _, err = run_cli(["record-m0", "--root", str(self.root)], linux_host())
        self.assertEqual(code, 1)
        self.assertIn("not passed", err)
        ev = json.loads((self.root / ".engine" / "evidence" / "M0.json").read_text())
        ev["gates_passed"] = self.load("milestones.json")["milestones"][0]["gates"]
        write(self.root / ".engine" / "evidence" / "M0.json", json.dumps(ev))
        code, out, err = run_cli(["record-m0", "--root", str(self.root)], linux_host())
        self.assertEqual(code, 0, err)
        self.assertIn("M0: walking skeleton (engine-architect)", self.git("log", "--format=%s"))

    def test_co_architect_profile_requires_approval_without_framework(self):
        self.prepare()
        prof = self.load("profile.json")
        prof["mode"] = "co_architect"
        write(self.root / ".engine" / "profile.json", json.dumps(prof))
        code, _, err = run_cli(["record-m0", "--root", str(self.root)], linux_host())
        self.assertEqual(code, 1)
        self.assertIn("co_architect session", err)
        code, _, err = run_cli(["record-m0", "--root", str(self.root), "--commit-approved"], linux_host())
        self.assertEqual(code, 0, err)

    def test_hook_failure_is_not_bypassed(self):
        self.prepare()
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\necho blocked by hook >&2\nexit 1\n")
        hook.chmod(0o755)
        code, _, err = run_cli(["record-m0", "--root", str(self.root)], linux_host())
        self.assertEqual(code, 1)
        self.assertIn("blocked by hook", err)
        self.assertEqual(self.load("milestones.json")["milestones"][0]["status"], "pending")


# ------------------------------------------------------------------------------------------------
class TemplateAndCliTests(unittest.TestCase):
    def test_adr_template_sections_and_variables(self):
        text = (ac.TEMPLATE_DIR / "adr-template.md").read_text()
        for section in ("## Status", "## Date", "## Context", "## Decision", "### Positive", "### Negative",
                        "### Neutral", "## Fallback ladder", "## Performance Impact", "## Platform Compatibility",
                        "## Verification", "## Alternatives Considered"):
            self.assertIn(section, text)
        rendered = ac.build_adr("ADR-0001", "T", "Accepted", "c", "d")
        self.assertNotIn("{{", rendered)

    def test_progress_template_entry_format(self):
        text = (ac.TEMPLATE_DIR / "progress-template.md").read_text()
        self.assertIn("## {{UTC}} {{SKILL}} {{MILESTONE}} {{EVENT}}", text)
        self.assertIn("`## <utc> <skill> <milestone> <event>`", text)

    def test_every_subcommand_has_help(self):
        for cmd in ("probe-host", "discover-host", "discover-providers", "infer", "init", "adopt", "validate",
                    "new-adr", "extend", "escalate", "gen-verify", "record-m0"):
            proc = subprocess.run([sys.executable, str(SCRIPT), cmd, "--help"], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, cmd)
            self.assertIn("--", proc.stdout)
        proc = subprocess.run([sys.executable, str(SCRIPT), "bogus"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)

    def test_json_output_is_deterministic(self):
        os.environ["ARCHITECT_CTL_FIXED_UTC"] = FIXED_UTC
        try:
            a = run_cli(["infer", "--prompt", "rts with 10000 units"])[1]
            b = run_cli(["infer", "--prompt", "rts with 10000 units"])[1]
        finally:
            os.environ.pop("ARCHITECT_CTL_FIXED_UTC", None)
        self.assertEqual(a, b)
        self.assertTrue(a.endswith("}\n"))
        self.assertEqual(a, ac.dumps(json.loads(a)))


class CatalogPruningTests(unittest.TestCase):
    """The catalog superset is pruned per profile: modules crossed off, kept ones downshifted, axes as switches."""

    def infer(self, prompt, **kw):
        profile, ms = ac.infer_all(prompt, **kw)
        return profile, ms["milestones"], ac.prune_profile(profile)

    def test_pacman_never_keeps_tier3_or_streaming(self):
        for prompt in ("Build an engine for a Pac-Man style maze arcade game",
                       "pacman clone, single screen, keyboard and gamepad",
                       "retro arcade maze chase game like pac-man for PC and Switch"):
            profile, ms, pr = self.infer(prompt)
            with self.subTest(prompt=prompt):
                self.assertEqual((profile["genre"], profile["scale_tier"], profile["dimensionality"]),
                                 ("2d_arcade", "tier1_indie", "2d"))
                self.assertEqual(profile["performance"]["content_residency"], "resident")
                for mid in ac.TIER3_ONLY_MODULES + ("gpu_driven_culling", "streaming", "jobs", "physics", "net",
                                                     "online", "editor", "vfx"):
                    self.assertNotEqual(pr["status"][mid], "kept", mid)
                self.assertEqual(pr["conflicts"], [])
                bps = {b for m in ms for b in m["required_blueprints"]}
                for bp in ("jobs-and-threading", "frame-graph-and-gpu-driven", "networking-and-multiplayer"):
                    self.assertNotIn(bp, bps)
                self.assertNotIn("Physics + math", [m["title"] for m in ms])
                self.assertIn("Sprite batcher", pr["defaults"]["renderer"]["choice"])
                self.assertIn("Flat SoA", pr["defaults"]["ecs"]["choice"])
                self.assertIn("synchronous", pr["defaults"]["io"]["choice"])
                self.assertIn("SDL_GPU", pr["defaults"]["rhi"]["choice"])
                self.assertNotIn("archetype", pr["defaults"]["ecs"]["choice"].lower())

    def test_kept_modules_downshift_to_the_tier(self):
        _, _, pac = self.infer("Pac-Man style maze arcade game")
        _, _, ow = self.infer("AAA open-world RPG, team of 300, 48 months")
        for mid in ("rhi", "renderer", "ecs", "assets"):
            self.assertNotEqual(pac["defaults"][mid], ow["defaults"][mid], mid)

    def test_streaming_follows_the_memory_budget_not_the_genre(self):
        cases = [("Pac-Man style maze arcade game", "resident", False),
                 ("2D platformer with 40 levels", "per_level", True),
                 ("2D platformer with 3 levels", "resident", False),
                 ("AAA open-world RPG, team of 300", "streamed", True),
                 ("puzzle game with 30 levels of hand-painted 4k textures", "per_level", True)]
        for prompt, residency, kept in cases:
            profile, ms, pr = self.infer(prompt)
            with self.subTest(prompt=prompt):
                self.assertEqual(profile["performance"]["content_residency"], residency)
                self.assertEqual(pr["status"]["streaming"] == "kept", kept)
                world = next(m for m in ms if m["title"] == "World")
                if residency == "per_level":
                    self.assertIn("Per-level", pr["defaults"]["streaming"]["choice"])
                    self.assertTrue(any("level load/unload" in d for d in world["deliverables"]))
                if residency == "streamed":
                    self.assertTrue(any("lower LOD instead of stalling" in d for d in world["deliverables"]))

    def test_xr_is_a_switch_that_tightens_streaming(self):
        _, _, pr = self.infer("AAA open-world VR crime game for PCVR only, team of 200, 36 months")
        self.assertEqual(pr["status"]["streaming"], "kept")
        self.assertTrue(any("never blocks a frame" in c for c in pr["constraints"]))
        self.assertEqual(pr["conflicts"], [])
        _, _, flat = self.infer("AAA open-world RPG, team of 300")
        self.assertFalse(any("never blocks a frame" in c for c in flat["constraints"]))

    def test_maximal_design_conflicts_are_detected(self):
        _, _, pr = self.infer("AAA open-world VR crime game for PCVR and Quest 3 standalone, team of 200, 36 months")
        self.assertTrue(any("standalone_mobile_openxr requires performance.content_residency" in c
                            for c in pr["conflicts"]), pr["conflicts"])

    def test_scenario_prunes(self):
        expect = {
            "Build an engine for a 2D bullet-hell roguelike": {"net": False, "streaming": False, "jobs": False},
            "2D rollback fighting game, 3 devs": {"net": True, "online": True},
            "3D RTS with 10,000 units, lockstep multiplayer, team of 8": {"jobs": True, "gpu_driven_culling": True,
                                                                         "net": True},
            "standalone + PCVR physics VR shooter": {"xr": True, "gpu_driven_culling": False, "work_graphs": False},
        }
        for prompt, want in expect.items():
            _, _, pr = self.infer(prompt)
            for mid, kept in want.items():
                with self.subTest(prompt=prompt, module=mid):
                    self.assertEqual(pr["status"][mid] == "kept", kept)

    def test_prune_cli_writes_pruning_json(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            profile, _ = ac.infer_all("Pac-Man style maze arcade game")
            (root / ".engine").mkdir()
            (root / ".engine" / "profile.json").write_text(json.dumps(profile))
            r = subprocess.run([sys.executable, str(SCRIPT), "prune", "--root", td, "--write"],
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            written = json.loads((root / ".engine" / "pruning.json").read_text())
            self.assertEqual(written["status"]["streaming"], "crossed_off")
            self.assertEqual(written["status"]["xr"], "crossed_off")  # no skeleton in this root


if __name__ == "__main__":
    unittest.main()
