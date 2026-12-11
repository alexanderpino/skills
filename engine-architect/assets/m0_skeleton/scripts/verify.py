#!/usr/bin/env python3
"""Headless gate runner for one milestone (stdlib only, Python >= 3.9).

  python3 scripts/verify.py --milestone <ID> [--root DIR] [--gates a,b] [--json-out PATH]
                            [--bless visual|replay|xr_stereo|perf]
  python3 scripts/verify.py --selftest

Gates come from .engine/milestones.json (the milestone's "gates") unless --gates is given. Every
gate is run for real; a gate whose tool or backend is missing FAILS with the reason, it is never
skipped as a pass. Results go to .engine/evidence/<ID>.json (the "evidence" object of
milestones.schema.json; commit = short HEAD SHA) and, with --json-out, a detailed report.

Host override: when .engine/host-conventions.json has config.build_cmd / config.test_cmd, the
configure+build gates run build_cmd and the unit gate runs test_cmd instead of the presets.

--bless writes the reference for one gate (golden images, replay hash, perf baseline) from the
current build and exits; review the diff of the blessed files before committing them.

Exit codes: 0 all requested gates passed, 1 a gate failed, 2 usage or contract error.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

GATES = ["configure", "build", "unit", "sanitizers", "tsan", "replay", "asset_lint", "visual",
         "gpu_validation", "xr_stereo", "perf", "ratchet"]
BLESSABLE = ["visual", "replay", "xr_stereo", "perf"]
EXE = ".exe" if os.name == "nt" else ""

SANITIZER_RE = re.compile(r"ERROR: AddressSanitizer|ERROR: LeakSanitizer|WARNING: ThreadSanitizer|"
                          r"ERROR: ThreadSanitizer|runtime error:|SUMMARY: UndefinedBehaviorSanitizer")
WARNING_RE = re.compile(r"(?:^|\s)warning(?: [A-Z]+\d+)?:", re.MULTILINE)
GPU_ERROR_RE = re.compile(r"Validation Error|SYNC-HAZARD|D3D12 ERROR|CORRUPTION")
CTEST_RE = re.compile(r"(\d+)% tests passed, (\d+) tests? failed out of (\d+)")

# Sync validation is opt-in in the Khronos validation layer; these keys enable it through the layer
# settings file. Key names follow the layer's documented vk_layer_settings.txt format: confirm them
# against the installed layer version (probe/verify at build time).
VK_LAYER_SETTINGS = """khronos_validation.validate_sync = true
khronos_validation.validate_best_practices = false
khronos_validation.report_flags = error,warn
khronos_validation.debug_action = VK_DBG_LAYER_ACTION_LOG_MSG
khronos_validation.log_filename = stdout
"""


class ContractError(Exception):
    """Usage or repository-contract problem: reported with exit code 2."""


class Gate:
    def __init__(self, name: str, ok: bool, detail: str, seconds: float = 0.0) -> None:
        self.name, self.ok, self.detail, self.seconds = name, ok, detail, seconds


class Ctx:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.engine_dir = root / ".engine"
        self.log_dir = root / "build" / "verify"
        self.profile = load_json(self.engine_dir / "profile.json") or {}
        conventions = load_json(self.engine_dir / "host-conventions.json") or {}
        self.config = conventions.get("config") or {}
        self.thresholds = load_json(root / "tests" / "golden" / "thresholds.json") or {}
        self.bin_dir = root / "build" / "ci" / "bin"
        self.results: dict[str, Gate] = {}
        self.notes: list[str] = []
        self.tests_passed = 0
        self.tests_failed = 0
        self.sanitizer_errors = 0
        self.gpu_validation_errors = 0
        self.replay_hash: str | None = None
        self.ssim_values: list[float] = []
        self.flip_mean: float | None = None
        self.build_warnings: int | None = None

    def exe(self, name: str) -> Path:
        return self.bin_dir / (name + EXE)

    def run(self, cmd: list[str] | str, log: str, env: dict | None = None, timeout: int = 3600) -> tuple[int, str]:
        """Run a command, tee combined output to build/verify/<log>.log, return (rc, output)."""
        self.log_dir.mkdir(parents=True, exist_ok=True)
        full_env = dict(os.environ)
        full_env.update(env or {})
        shell = isinstance(cmd, str)
        try:
            proc = subprocess.run(cmd, cwd=self.root, env=full_env, shell=shell, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=timeout, check=False)
            out = proc.stdout.decode("utf-8", errors="replace")
            rc = proc.returncode
        except FileNotFoundError as exc:
            out, rc = f"command not found: {exc}", 127
        except subprocess.TimeoutExpired:
            out, rc = f"timed out after {timeout} s", 124
        (self.log_dir / f"{log}.log").write_text(
            f"$ {cmd if shell else ' '.join(cmd)}\n{out}\n[exit {rc}]\n", encoding="utf-8")
        return rc, out

    def gate(self, name: str) -> Gate:
        """Run a gate once per invocation; ratchet reuses build/unit results instead of re-running."""
        if name not in self.results:
            start = time.monotonic()
            ok, detail = GATE_FUNCS[name](self)
            self.results[name] = Gate(name, ok, detail, time.monotonic() - start)
        return self.results[name]


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def tail(text: str, lines: int = 6) -> str:
    return " | ".join(line.strip() for line in text.strip().splitlines()[-lines:])


def parse_ctest(out: str) -> tuple[int, int] | None:
    """(passed, failed) from the ctest summary line, or None when ctest printed none."""
    m = CTEST_RE.search(out)
    if m:
        failed, total = int(m.group(2)), int(m.group(3))
        return total - failed, failed
    if "No tests were found" in out:
        return 0, 0
    return None


def count_warnings(out: str) -> int:
    return len(WARNING_RE.findall(out))


def has_preset(ctx: Ctx, name: str) -> bool:
    presets = load_json(ctx.root / "CMakePresets.json") or {}
    return any(p.get("name") == name for p in presets.get("configurePresets", []))


# ------------------------------------------------------------------------------- gates

def gate_configure(ctx: Ctx) -> tuple[bool, str]:
    if ctx.config.get("build_cmd"):
        rc, out = ctx.run(ctx.config["build_cmd"], "host_build")
        ctx.build_warnings = count_warnings(out)
        return rc == 0, f"host build_cmd exit {rc}" + ("" if rc == 0 else f": {tail(out)}")
    if not (ctx.root / "CMakePresets.json").is_file():
        return False, "no CMakePresets.json and no config.build_cmd in .engine/host-conventions.json"
    rc, out = ctx.run(["cmake", "--preset", "ci"], "configure")
    return rc == 0, "cmake --preset ci" + (" ok" if rc == 0 else f" exit {rc}: {tail(out)}")


def gate_build(ctx: Ctx) -> tuple[bool, str]:
    if ctx.config.get("build_cmd"):
        configured = ctx.gate("configure")
        return configured.ok, f"host build_cmd ({ctx.build_warnings} warning(s), counted by ratchet)"
    if not ctx.gate("configure").ok:
        return False, "configure failed"
    rc, out = ctx.run(["cmake", "--build", "--preset", "ci"], "build")
    ctx.build_warnings = count_warnings(out)
    if rc != 0:
        return False, f"build exit {rc}: {tail(out)}"
    if ctx.build_warnings:
        return False, f"{ctx.build_warnings} compiler warning(s); the gate requires zero"
    return True, "0 warnings"


def gate_unit(ctx: Ctx) -> tuple[bool, str]:
    if ctx.config.get("test_cmd"):
        if not ctx.gate("build").ok:
            return False, "build failed"
        rc, out = ctx.run(ctx.config["test_cmd"], "unit")
        counts = parse_ctest(out)
        if counts:
            ctx.tests_passed, ctx.tests_failed = counts
        elif rc != 0:
            ctx.tests_failed = max(ctx.tests_failed, 1)
        return rc == 0, f"host test_cmd exit {rc}" + (f" ({counts[0]} passed, {counts[1]} failed)" if counts else "")
    if not ctx.gate("build").ok:
        return False, "build failed"
    rc, out = ctx.run(["ctest", "--preset", "ci", "-L", "unit|degenerate"], "unit")
    counts = parse_ctest(out)
    if counts is None:
        return False, f"no ctest summary (exit {rc}): {tail(out)}"
    ctx.tests_passed, ctx.tests_failed = counts
    if counts[0] + counts[1] == 0:
        return False, "no tests matched -L unit|degenerate"
    return rc == 0 and counts[1] == 0, f"{counts[0]} passed, {counts[1]} failed"


def sanitizer_run(ctx: Ctx, preset: str, labels: str | None) -> tuple[bool, str]:
    if not has_preset(ctx, preset):
        return False, f"CMakePresets.json has no '{preset}' preset"
    steps = [(["cmake", "--preset", preset], f"{preset}_configure"),
             (["cmake", "--build", "--preset", preset], f"{preset}_build")]
    test_cmd = ["ctest", "--preset", preset] + (["-L", labels] if labels else [])
    steps.append((test_cmd, f"{preset}_test"))
    reports = 0
    for cmd, log in steps:
        rc, out = ctx.run(cmd, log)
        reports += len(SANITIZER_RE.findall(out))
        if rc != 0:
            ctx.sanitizer_errors += reports
            # A host without the sanitizer runtime fails here (link error); the log says which.
            return False, f"{' '.join(cmd[:3])} exit {rc} ({reports} sanitizer report(s)): {tail(out)}"
        if cmd[0] == "ctest":
            counts = parse_ctest(out)
            if counts is None or counts[0] + counts[1] == 0:
                return False, f"{preset}: no tests ran"
    ctx.sanitizer_errors += reports
    if reports:
        return False, f"{reports} sanitizer report(s) in passing tests; see build/verify/{preset}_test.log"
    return True, f"{preset}: 0 failures, 0 reports"


def gate_sanitizers(ctx: Ctx) -> tuple[bool, str]:
    return sanitizer_run(ctx, "asan", None)


def gate_tsan(ctx: Ctx) -> tuple[bool, str]:
    return sanitizer_run(ctx, "tsan", "unit|threading")


def need_app(ctx: Ctx) -> str | None:
    if not ctx.gate("build").ok:
        return "build failed"
    if not ctx.exe("engine_app").is_file():
        return f"engine_app not found at {ctx.exe('engine_app')}"
    return None


def replay_hash(ctx: Ctx, extra: list[str], log: str) -> tuple[str | None, str]:
    cmd = [str(ctx.exe("engine_app")), "--headless", "--frames", "600", "--seed", "1234", "--input-script",
           str(ctx.root / "tests" / "replays" / "smoke.input"), "--print-hash"] + extra
    rc, out = ctx.run(cmd, log, timeout=600)
    m = re.search(r"STATE_HASH ([0-9a-f]{16})", out)
    if rc != 0 or not m:
        return None, f"engine_app exit {rc}: {tail(out)}"
    return m.group(1), ""


def gate_replay(ctx: Ctx) -> tuple[bool, str]:
    missing = need_app(ctx)
    if missing:
        return False, missing
    hashes = []
    for i, extra in enumerate(([], [], ["--threads", "1"])):
        h, err = replay_hash(ctx, extra, f"replay_{i}")
        if h is None:
            return False, err
        hashes.append(h)
    ctx.replay_hash = hashes[0]
    if len(set(hashes)) != 1:
        return False, f"non-deterministic: {hashes}"
    hash_file = ctx.root / "tests" / "replays" / "smoke.hash"
    if hash_file.is_file() and ctx.profile.get("determinism", "replay_same_binary") != "none":
        blessed = hash_file.read_text(encoding="utf-8").strip()
        if blessed != hashes[0]:
            return False, (f"hash {hashes[0]} != blessed {blessed}; if intended: "
                           f"verify.py --milestone <ID> --gates replay --bless replay")
        return True, f"{hashes[0]} (3 runs, matches smoke.hash)"
    return True, f"{hashes[0]} (3 runs identical; no blessed hash compared)"


def gate_asset_lint(ctx: Ctx) -> tuple[bool, str]:
    gen = ctx.root / "tools" / "asset-pipeline" / "procedural_assets.py"
    lint = ctx.root / "tools" / "validators" / "asset_lint.py"
    if not lint.is_file():
        return False, "tools/validators/asset_lint.py not found"
    if gen.is_file():
        rc, out = ctx.run([sys.executable, str(gen), "--out", str(ctx.root / "build" / "procedural")], "procedural")
        if rc != 0:
            return False, f"procedural_assets.py exit {rc}: {tail(out)}"
    rc, out = ctx.run([sys.executable, str(lint), "assets/raw", "build/procedural", "--json"], "asset_lint")
    try:
        report = json.loads(out[out.index("{"):])
    except ValueError:
        return False, f"asset_lint output not JSON (exit {rc}): {tail(out)}"
    detail = f"{report['files_checked']} file(s), {report['errors']} error(s), {report['warnings']} warning(s)"
    return rc == 0 and report["errors"] == 0, detail


def image_diff(ctx: Ctx, ref: Path, test: Path, ssim_min: float, log: str,
               expect_differ: bool = False) -> tuple[bool, dict | None, str]:
    tool = ctx.exe("verify_image_diff")
    if not tool.is_file():
        return False, None, f"verify_image_diff not found at {tool}"
    if not ref.is_file():
        return False, None, f"golden {ref.relative_to(ctx.root)} missing; create it with --bless"
    cmd = [str(tool), str(ref), str(test), "--ssim-min", f"{ssim_min}"] + (["--expect-differ"] if expect_differ else [])
    rc, out = ctx.run(cmd, log, timeout=600)
    try:
        report = json.loads(out[out.index("{"):out.rindex("}") + 1])
    except ValueError:
        report = None
    return rc == 0, report, tail(out, 2)


def flip_compare(ctx: Ctx, ref: Path, test: Path) -> None:
    """Optional perceptual metric: runs an installed `flip` CLI (FLIP is not reimplemented here)."""
    flip = shutil.which("flip")
    if not flip:
        ctx.notes.append("flip CLI not on PATH: flip_mean not measured")
        return
    with tempfile.TemporaryDirectory() as tmp:
        ref_png, test_png = Path(tmp) / "ref.png", Path(tmp) / "test.png"
        try:
            ref_png.write_bytes(ppm_to_png(ref.read_bytes()))
            test_png.write_bytes(ppm_to_png(test.read_bytes()))
        except ValueError as exc:
            ctx.notes.append(f"flip skipped: {exc}")
            return
        rc, out = ctx.run([flip, "-r", str(ref_png), "-t", str(test_png)], "flip", timeout=600)
    m = re.search(r"Mean:\s*([0-9.eE+-]+)", out)
    if rc == 0 and m:
        ctx.flip_mean = float(m.group(1))
    else:
        ctx.notes.append(f"flip CLI ran but no 'Mean:' parsed (exit {rc}); check its argument syntax")


def gate_visual(ctx: Ctx) -> tuple[bool, str]:
    missing = need_app(ctx)
    if missing:
        return False, missing
    cfg = ctx.thresholds.get("visual", {})
    capture = ctx.root / "build" / "capture" / "frame.ppm"
    capture.parent.mkdir(parents=True, exist_ok=True)
    rc, out = ctx.run([str(ctx.exe("engine_app")), "--headless", "--frames", "60", "--capture", str(capture)],
                      "visual_capture", timeout=600)
    if rc != 0:
        return False, f"engine_app exit {rc}: {tail(out)}"
    golden = ctx.root / cfg.get("golden", "tests/golden/m0_reference.ppm")
    ok, report, detail = image_diff(ctx, golden, capture, float(cfg.get("ssim_min", 0.99)), "visual_diff")
    if report and "ssim" in report:
        ctx.ssim_values.append(report["ssim"])
        flip_compare(ctx, golden, capture)
        return ok, f"ssim {report['ssim']:.6f} (min {report['ssim_min']:.3f}), max channel diff {report['max_channel_diff']}"
    return False, detail


def lavapipe_icd() -> Path | None:
    for d in ("/usr/share/vulkan/icd.d", "/etc/vulkan/icd.d", "/usr/local/share/vulkan/icd.d"):
        p = Path(d)
        if p.is_dir():
            for f in sorted(p.glob("lvp_icd*.json")):
                return f
    return None


def gate_gpu_validation(ctx: Ctx) -> tuple[bool, str]:
    missing = need_app(ctx)
    if missing:
        return False, missing
    log = ctx.root / "build" / "gpu_validation.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    env: dict[str, str] = {}
    if os.name == "nt":
        cmd = [str(ctx.exe("engine_app")), "--backend", "d3d12", "--warp", "--d3d12-debug", "--headless",
               "--frames", "120", "--validation-log", str(log)]
    else:
        settings = ctx.root / "build" / "vk_layer_settings.txt"
        settings.write_text(VK_LAYER_SETTINGS, encoding="utf-8")
        env = {"VK_INSTANCE_LAYERS": "VK_LAYER_KHRONOS_validation", "VK_LAYER_SETTINGS_PATH": str(settings)}
        icd = lavapipe_icd()
        if icd:
            env["VK_DRIVER_FILES"] = str(icd)
            env["VK_ICD_FILENAMES"] = str(icd)
        else:
            ctx.notes.append("no lavapipe ICD found (lvp_icd*.json); the Vulkan run uses whatever driver the loader finds")
        cmd = [str(ctx.exe("engine_app")), "--backend", "vulkan", "--headless", "--frames", "120",
               "--validation-log", str(log)]
    rc, out = ctx.run(cmd, "gpu_validation", env=env, timeout=900)
    text = out + (log.read_text(encoding="utf-8", errors="replace") if log.is_file() else "")
    errors = len(GPU_ERROR_RE.findall(text))
    ctx.gpu_validation_errors += errors
    if rc != 0:
        # Exit 64 at M0 is by design: no GPU backend is compiled until M1, so this gate cannot pass yet.
        return False, f"engine_app exit {rc}: {tail(out, 3)}"
    return errors == 0, f"{errors} validation error line(s)"


def gate_xr_stereo(ctx: Ctx) -> tuple[bool, str]:
    missing = need_app(ctx)
    if missing:
        return False, missing
    cfg = ctx.thresholds.get("xr_stereo", {})
    cap = ctx.root / "build" / "capture"
    cap.mkdir(parents=True, exist_ok=True)
    left, right = cap / "left.ppm", cap / "right.ppm"
    rc, out = ctx.run([str(ctx.exe("engine_app")), "--headless", "--xr", "null", "--frames", "60",
                       "--capture-stereo", str(left), str(right)], "xr_capture", timeout=600)
    if rc != 0:
        return False, f"engine_app exit {rc}: {tail(out)}"
    ssim_min = float(cfg.get("ssim_min", 0.99))
    details, ok_all = [], True
    for eye, test, key, default in (("left", left, "golden_left", "tests/golden/m0_left.ppm"),
                                    ("right", right, "golden_right", "tests/golden/m0_right.ppm")):
        ok, report, detail = image_diff(ctx, ctx.root / cfg.get(key, default), test, ssim_min, f"xr_{eye}")
        if report and "ssim" in report:
            ctx.ssim_values.append(report["ssim"])
            details.append(f"{eye} ssim {report['ssim']:.6f}")
        else:
            details.append(f"{eye}: {detail}")
        ok_all = ok_all and ok
    # Disparity check: identical eyes mean the per-eye view offset is not applied.
    ok, report, detail = image_diff(ctx, left, right, -1.0, "xr_disparity", expect_differ=True)
    min_diff = int(cfg.get("min_eye_max_channel_diff", 1))
    differ = bool(report) and report.get("max_channel_diff", 0) >= min_diff
    details.append(f"eyes differ (max channel diff {report.get('max_channel_diff') if report else 'n/a'})"
                   if differ else "eyes identical: no disparity")
    return ok_all and ok and differ, "; ".join(details)


def median(values: list[float]) -> float:
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def mann_whitney_p(x: list[float], y: list[float]) -> float:
    """Two-sided Mann-Whitney U p-value: normal approximation with tie and continuity correction."""
    n1, n2 = len(x), len(y)
    if n1 == 0 or n2 == 0:
        return 1.0
    combined = sorted([(v, 0) for v in x] + [(v, 1) for v in y])
    ranks = [0.0] * len(combined)
    tie_term = 0.0
    i = 0
    while i < len(combined):
        j = i
        while j + 1 < len(combined) and combined[j + 1][0] == combined[i][0]:
            j += 1
        for k in range(i, j + 1):
            ranks[k] = (i + j) / 2 + 1
        t = j - i + 1
        tie_term += t ** 3 - t
        i = j + 1
    r1 = sum(r for r, (_, g) in zip(ranks, combined) if g == 0)
    u = r1 - n1 * (n1 + 1) / 2
    n = n1 + n2
    mu = n1 * n2 / 2
    sigma = math.sqrt(n1 * n2 / 12 * ((n + 1) - tie_term / (n * (n - 1)))) if n > 1 else 0.0
    if sigma == 0:
        return 1.0
    z = max(abs(u - mu) - 0.5, 0.0) / sigma
    return math.erfc(z / math.sqrt(2))


def frame_budget(ctx: Ctx) -> tuple[float, str]:
    perf = ctx.profile.get("performance") or {}
    if "frame_budget_ms" in perf:
        return float(perf["frame_budget_ms"]), "profile.performance"
    host = ctx.config.get("performance") or {}
    if isinstance(host.get("frame_budget_ms"), (int, float)):
        return float(host["frame_budget_ms"]), "host-conventions"
    return float(ctx.thresholds.get("perf", {}).get("frame_budget_ms_default", 16.667)), "thresholds default"


def run_bench(ctx: Ctx) -> tuple[dict | None, str]:
    out_json = ctx.root / "build" / "perf.json"
    rc, out = ctx.run([str(ctx.exe("engine_app")), "--headless", "--bench", "600", "--json", str(out_json)],
                      "perf", timeout=900)
    data = load_json(out_json) if rc == 0 else None
    if not data or not data.get("samples_ms"):
        return None, f"engine_app exit {rc}: {tail(out)}"
    return data, ""


def gate_perf(ctx: Ctx) -> tuple[bool, str]:
    missing = need_app(ctx)
    if missing:
        return False, missing
    data, err = run_bench(ctx)
    if data is None:
        return False, err
    budget, source = frame_budget(ctx)
    p99 = float(data["p99_ms"])
    detail = f"p99 {p99:.3f} ms vs budget {budget:.3f} ms ({source})"
    ok = p99 <= budget
    base = load_json(ctx.root / "tests" / "perf" / "baseline.json")
    if base and base.get("samples_ms"):
        cfg = ctx.thresholds.get("perf", {})
        p = mann_whitney_p(data["samples_ms"], base["samples_ms"])
        m_new, m_base = median(data["samples_ms"]), median(base["samples_ms"])
        regress_pct = (m_new / m_base - 1.0) * 100.0 if m_base > 0 else 0.0
        regressed = p < float(cfg.get("mann_whitney_alpha", 0.05)) and \
            regress_pct > float(cfg.get("median_regression_pct", 5.0))
        detail += f"; vs baseline median {m_base:.4f} -> {m_new:.4f} ms ({regress_pct:+.1f}%), p={p:.4g}"
        ok = ok and not regressed
    else:
        detail += "; no tests/perf/baseline.json (bless one with --bless perf)"
    return ok, detail


def count_suppressions(root: Path) -> int:
    total = 0
    for path in root.rglob("*"):
        if "build" in path.parts or ".git" in path.parts or not path.is_file():
            continue
        name = path.name.lower()
        if name.endswith(".supp") or "suppressions" in name:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            total += sum(1 for line in lines if line.strip() and not line.lstrip().startswith("#"))
        elif path.suffix in (".h", ".hpp", ".cpp", ".cc", ".cxx", ".inl"):
            total += path.read_text(encoding="utf-8", errors="replace").count("no_sanitize")
    return total


def gate_ratchet(ctx: Ctx) -> tuple[bool, str]:
    baseline = load_json(ctx.engine_dir / "ratchet-baseline.json")
    source = ".engine/ratchet-baseline.json"
    if baseline is None:
        baseline = (ctx.profile.get("brownfield") or {}).get("baseline")
        source = "profile.brownfield.baseline"
    if baseline is None:
        baseline = {}
        source = "zero baseline (green-field)"
        ctx.notes.append("ratchet: no baseline file, every count must be 0")
    build = ctx.gate("build")
    unit = ctx.gate("unit")
    current: dict[str, int | None] = {"warnings": ctx.build_warnings if build.ok or ctx.build_warnings else None,
                                      "failing_tests": ctx.tests_failed if unit.ok or ctx.tests_failed else None,
                                      "sanitizer_suppressions": count_suppressions(ctx.root)}
    lint = ctx.root / "tools" / "validators" / "layering_lint.py"
    if lint.is_file():
        rc, out = ctx.run([sys.executable, str(lint), "--root", str(ctx.root), "--json"], "layering_lint")
        try:
            report = json.loads(out[out.index("{"):])
            current["platform_ifdef_leaks"] = int(report["platform_ifdef_leaks"])
            current["layering_violations"] = int(report["layering_violations"])
        except (ValueError, KeyError):
            current["platform_ifdef_leaks"] = current["layering_violations"] = None
    else:
        current["platform_ifdef_leaks"] = current["layering_violations"] = None
    over, unknown = [], []
    for key in ("warnings", "platform_ifdef_leaks", "layering_violations", "failing_tests", "sanitizer_suppressions"):
        value = current.get(key)
        if value is None:
            unknown.append(key)
        elif value > int(baseline.get(key, 0)):
            over.append(f"{key} {value} > {baseline.get(key, 0)}")
    counts = ", ".join(f"{k}={v}" for k, v in current.items())
    if unknown:
        return False, f"could not measure {', '.join(unknown)} (build/unit failed or layering_lint.py missing); {counts}"
    return not over, (f"over baseline: {'; '.join(over)}" if over else f"all <= baseline ({source}): {counts}")


GATE_FUNCS = {"configure": gate_configure, "build": gate_build, "unit": gate_unit, "sanitizers": gate_sanitizers,
              "tsan": gate_tsan, "replay": gate_replay, "asset_lint": gate_asset_lint, "visual": gate_visual,
              "gpu_validation": gate_gpu_validation, "xr_stereo": gate_xr_stereo, "perf": gate_perf,
              "ratchet": gate_ratchet}


# ------------------------------------------------------------------------------- bless

def bless(ctx: Ctx, what: str) -> int:
    missing = need_app(ctx)
    if missing:
        print(f"verify: cannot bless {what}: {missing}", file=sys.stderr)
        return 1
    app = str(ctx.exe("engine_app"))
    golden = ctx.root / "tests" / "golden"
    golden.mkdir(parents=True, exist_ok=True)
    if what == "visual":
        target = golden / "m0_reference.ppm"
        rc, out = ctx.run([app, "--headless", "--frames", "60", "--capture", str(target)], "bless_visual")
        written = [target]
    elif what == "xr_stereo":
        written = [golden / "m0_left.ppm", golden / "m0_right.ppm"]
        rc, out = ctx.run([app, "--headless", "--xr", "null", "--frames", "60", "--capture-stereo",
                           str(written[0]), str(written[1])], "bless_xr")
    elif what == "replay":
        h, err = replay_hash(ctx, [], "bless_replay")
        if h is None:
            print(f"verify: {err}", file=sys.stderr)
            return 1
        target = ctx.root / "tests" / "replays" / "smoke.hash"
        target.write_text(h + "\n", encoding="utf-8")
        rc, out, written = 0, "", [target]
    else:
        data, err = run_bench(ctx)
        if data is None:
            print(f"verify: {err}", file=sys.stderr)
            return 1
        target = ctx.root / "tests" / "perf" / "baseline.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        keep = {k: data[k] for k in ("engine", "backend", "os", "arch", "frames", "p50_ms", "p99_ms", "samples_ms")
                if k in data}
        keep["blessed_utc"] = utc_now()
        target.write_text(json.dumps(keep, indent=2) + "\n", encoding="utf-8")
        rc, out, written = 0, "", [target]
    if rc != 0:
        print(f"verify: bless {what} failed: {tail(out)}", file=sys.stderr)
        return 1
    for w in written:
        print(f"blessed {w.relative_to(ctx.root)}")
    print("review the change (git diff --stat) and commit it together with the code that caused it")
    return 0


# --------------------------------------------------------------------------- evidence

def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git_head(root: Path) -> str:
    try:
        proc = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=False)
    except FileNotFoundError:
        raise ContractError("git not found: evidence needs the commit SHA") from None
    sha = proc.stdout.decode().strip()
    if proc.returncode != 0 or not re.fullmatch(r"[0-9a-f]{7,40}", sha):
        raise ContractError(f"{root} is not a git repository with a commit; run: git init && git add -A && "
                            "git commit -m 'M0 skeleton'")
    return sha


def make_evidence(ctx: Ctx, commit: str, gates: list[str]) -> dict:
    ev = {"commit": commit, "utc": utc_now(), "tests_passed": ctx.tests_passed, "tests_failed": ctx.tests_failed,
          "gpu_validation_errors": ctx.gpu_validation_errors, "sanitizer_errors": ctx.sanitizer_errors,
          "gates_passed": [g for g in gates if ctx.results[g].ok], "replay_hash": ctx.replay_hash,
          "ssim_min": min(ctx.ssim_values) if ctx.ssim_values else None, "flip_mean": ctx.flip_mean,
          "timings_ms": {g: round(ctx.results[g].seconds * 1000.0, 1) for g in gates}}
    failed = [f"{g}: {ctx.results[g].detail}" for g in gates if not ctx.results[g].ok]
    notes = ([f"host {platform.system()} {platform.machine()}, python {platform.python_version()}"]
             + [f"FAILED {f}" for f in failed] + ctx.notes)
    ev["notes"] = "; ".join(notes)
    return ev


def resolve_gates(ctx: Ctx, milestone: str, gates_arg: str | None) -> list[str]:
    if gates_arg:
        gates = [g.strip() for g in gates_arg.split(",") if g.strip()]
    else:
        doc = load_json(ctx.engine_dir / "milestones.json")
        if doc is None:
            raise ContractError(".engine/milestones.json not found (or invalid JSON); pass --gates explicitly")
        match = [m for m in doc.get("milestones", []) if m.get("id") == milestone]
        if not match:
            raise ContractError(f"milestone {milestone} not in .engine/milestones.json")
        gates = list(match[0].get("gates", []))
    unknown = [g for g in gates if g not in GATES]
    if unknown or not gates:
        raise ContractError(f"unknown or empty gate list {unknown or gates}; valid: {', '.join(GATES)}")
    return [g for g in GATES if g in gates]


def print_table(ctx: Ctx, gates: list[str]) -> None:
    width = max(len(g) for g in gates)
    print(f"\n{'gate'.ljust(width)}  result  seconds  detail")
    for g in gates:
        r = ctx.results[g]
        print(f"{g.ljust(width)}  {'PASS' if r.ok else 'FAIL'}    {r.seconds:7.1f}  {r.detail}")


# ------------------------------------------------------------------------------ helpers

def ppm_to_png(data: bytes) -> bytes:
    """Binary P6 (maxval 255) to an 8-bit RGB PNG with stored deflate blocks."""
    tokens, pos = [], 0
    while len(tokens) < 4:
        while pos < len(data) and data[pos:pos + 1].isspace():
            pos += 1
        if data[pos:pos + 1] == b"#":
            while pos < len(data) and data[pos:pos + 1] != b"\n":
                pos += 1
            continue
        start = pos
        while pos < len(data) and not data[pos:pos + 1].isspace():
            pos += 1
        if start == pos:
            raise ValueError("truncated PPM header")
        tokens.append(data[start:pos])
    if tokens[0] != b"P6" or tokens[3] != b"255":
        raise ValueError("only binary P6 with maxval 255 is supported")
    w, h = int(tokens[1]), int(tokens[2])
    pixels = data[pos + 1: pos + 1 + w * h * 3]
    if len(pixels) != w * h * 3:
        raise ValueError("PPM pixel data truncated")
    raw = b"".join(b"\x00" + pixels[y * w * 3:(y + 1) * w * 3] for y in range(h))
    z = bytearray(b"\x78\x01")
    for off in range(0, len(raw), 65535):
        block = raw[off:off + 65535]
        z += bytes([1 if off + 65535 >= len(raw) else 0]) + struct.pack("<HH", len(block), len(block) ^ 0xFFFF) + block
    z += struct.pack(">I", zlib.adler32(raw) & 0xFFFFFFFF)

    def chunk(tag: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", bytes(z)) + chunk(b"IEND", b""))


def selftest() -> int:
    failures: list[str] = []

    def expect(cond: bool, what: str) -> None:
        if not cond:
            failures.append(what)

    p = mann_whitney_p([1, 2, 3, 4, 5], [6, 7, 8, 9, 10])
    expect(abs(p - 0.0122) < 5e-4, f"Mann-Whitney p for disjoint samples: got {p:.5f}, expected ~0.0122")
    expect(mann_whitney_p([1.0] * 5, [1.0] * 5) == 1.0, "identical tied samples must give p = 1")
    expect(abs(median([3, 1, 2]) - 2) < 1e-12 and abs(median([4, 1, 2, 3]) - 2.5) < 1e-12, "median")
    expect(parse_ctest("100% tests passed, 0 tests failed out of 11") == (11, 0), "ctest all pass")
    expect(parse_ctest("91% tests passed, 1 tests failed out of 11") == (10, 1), "ctest one failure")
    expect(parse_ctest("No tests were found!!!") == (0, 0), "ctest no tests")
    expect(parse_ctest("garbage") is None, "ctest no summary")
    expect(count_warnings("a.cpp:1:2: warning: unused [-Wunused]\nb.cpp(3): warning C4100: x\nok\n") == 2,
           "warning counter (GCC/Clang + MSVC)")
    expect(len(SANITIZER_RE.findall("x.cpp:3:5: runtime error: signed overflow\n==1==ERROR: AddressSanitizer: "
                                    "heap-use-after-free")) == 2, "sanitizer report counter")
    expect(len(GPU_ERROR_RE.findall("Validation Error: [ VUID-x ]\nSYNC-HAZARD-WRITE-AFTER-READ\nfine")) == 2,
           "gpu validation counter")
    png = ppm_to_png(b"P6\n# c\n2 1\n255\n" + bytes([255, 0, 0, 0, 255, 0]))
    expect(png.startswith(b"\x89PNG") and zlib.decompress(png[png.index(b"IDAT") + 4:-16]) ==
           b"\x00" + bytes([255, 0, 0, 0, 255, 0]), "ppm_to_png round trip")
    with tempfile.TemporaryDirectory() as tmp:
        ctx = Ctx(Path(tmp))
        for g in GATES:
            ctx.results[g] = Gate(g, g != "gpu_validation", "selftest")
        ev = make_evidence(ctx, "abcdef1", GATES)
        required = {"commit", "utc", "tests_passed", "tests_failed", "gpu_validation_errors", "sanitizer_errors",
                    "gates_passed"}
        allowed = required | {"replay_hash", "ssim_min", "flip_mean", "timings_ms", "notes"}
        expect(required <= set(ev) and set(ev) <= allowed, "evidence keys match milestones.schema.json")
        expect("gpu_validation" not in ev["gates_passed"] and len(ev["gates_passed"]) == 11, "gates_passed")
        try:
            resolve_gates(ctx, "M0", None)
            failures.append("missing milestones.json must be a contract error")
        except ContractError:
            pass
        expect(resolve_gates(ctx, "M0", "visual,build") == ["build", "visual"], "gate order follows canonical list")
        try:
            git_head(Path(tmp))
            failures.append("non-git directory must be a contract error")
        except ContractError:
            pass
    if failures:
        for f in failures:
            print(f"SELFTEST FAIL: {f}", file=sys.stderr)
        return 1
    print("verify selftest: ok")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Run milestone gates headless and write evidence")
    ap.add_argument("--milestone", help="milestone id, e.g. M0")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent), help="repository root")
    ap.add_argument("--gates", help="comma-separated gates (default: the milestone's gates)")
    ap.add_argument("--json-out", help="write a detailed JSON report here")
    ap.add_argument("--bless", choices=BLESSABLE, help="write the reference for one gate and exit")
    ap.add_argument("--selftest", action="store_true", help="run the built-in self test")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.milestone or not re.fullmatch(r"M([0-9]+|_FINAL)", args.milestone):
        print("verify: --milestone M<n>|M_FINAL is required", file=sys.stderr)
        return 2
    ctx = Ctx(Path(args.root).resolve())
    try:
        if args.bless:
            return bless(ctx, args.bless)
        commit = git_head(ctx.root)
        gates = resolve_gates(ctx, args.milestone, args.gates)
    except ContractError as exc:
        print(f"verify: {exc}", file=sys.stderr)
        return 2
    for g in gates:
        r = ctx.gate(g)
        print(f"[{'PASS' if r.ok else 'FAIL'}] {g}: {r.detail}", flush=True)
    print_table(ctx, gates)
    evidence = make_evidence(ctx, commit, gates)
    ev_path = ctx.engine_dir / "evidence" / f"{args.milestone}.json"
    ev_path.parent.mkdir(parents=True, exist_ok=True)
    ev_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(f"\nevidence: {ev_path.relative_to(ctx.root)}")
    if args.json_out:
        report = {"milestone": args.milestone, "evidence": evidence,
                  "gates": [{"name": g, "pass": ctx.results[g].ok, "seconds": round(ctx.results[g].seconds, 3),
                             "detail": ctx.results[g].detail} for g in ctx.results]}
        Path(args.json_out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0 if all(ctx.results[g].ok for g in gates) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
