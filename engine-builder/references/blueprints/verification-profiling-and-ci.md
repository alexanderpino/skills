# Verification, Profiling and CI — Blueprint

> **Load when:** every milestone that adds or changes a gate (`gpu_validation`, `visual`, `xr_stereo`, `perf`,
> `sanitizers`, `tsan`, `ratchet`), the milestone that migrates the M0 harness to GoogleTest, the CI milestone, and any
> milestone whose gate fails for reasons in the gate machinery itself · **Module paths:** `tests/`, `tools/validators/`,
> `scripts/` · **Tiers:** `tier1_indie`, `tier2_aa`, `tier3_aaa` (hardware perf runners, nightly GPU-based validation
> and console devkit gates are tier3-only) · **Prerequisite blueprints:** none (M0 already ships the harness,
> `scripts/verify.py`, `verify_image_diff`, Null backends and `PROFILE_SCOPE`).

The builder owns verification: implementation may be delegated, gates never are. A gate that cannot run on this host
FAILS with a reason; it is never skipped, mocked or reported green.

## Decision summary

| Concern | tier1_indie | tier2_aa | tier3_aaa | Choose the alternative when | Rung-1 fallback |
| --- | --- | --- | --- | --- | --- |
| Test framework | M0 `tests/harness/engine_test.h` | GoogleTest via vcpkg from M1 (ADR) | GoogleTest + Google Benchmark | stay on the M0 harness while total tests < 200 and no parameterised/death tests are needed | M0 harness |
| GPU validation (Linux) | lavapipe + `VK_LAYER_KHRONOS_validation` + sync validation | same | same + nightly hardware runners | — | lavapipe core validation, sync gap as debt ADR |
| GPU validation (Windows) | WARP + `ID3D12Debug` + `ID3D12InfoQueue` | same | + GPU-based validation nightly (slow) | only when the profile targets D3D12 | Vulkan-on-lavapipe evidence only |
| macOS | Metal API validation on a real-GPU runner, else the gate FAILS with reason | same | same | — | evidence from the Linux job |
| Image metric | SSIM (LDR goldens) | SSIM + FLIP when `tools.flip_cli` | FLIP / ΔE2000 for HDR | FLIP when goldens contain TAA/noise-free HDR content | SSIM only |
| Perf statistics | Mann-Whitney U vs baseline, p < 0.05 and > 5% median | same | + nightly alert p < 0.01 and > 2% median or Cliff's δ > 0.2 | — | p99 ≤ budget only |
| Profiler | `PROFILE_SCOPE` ring buffer | + Tracy (`ENGINE_TRACY=1`) | + PIX / vendor GPU captures | Tracy when > 3 subsystems run on jobs | ring buffer |
| XR | `NullXRBackend` stereo goldens | + Monado `XR_MND_headless` when probed | same | Monado when `host-capabilities.xr.headless_capable` | NullXR only |

## 1. Test pyramid and Null backends

| Layer | Content | Location / CTest label | Budget |
| --- | --- | --- | --- |
| unit | pure functions, data transforms, degenerate inputs | `tests/unit/` · `unit`, `degenerate` | whole per-PR suite 3–5 min |
| threading | races, ordering, lock rank | `tests/unit/` · `threading` (runs in `tsan`) | inside per-PR budget |
| integration | real subsystems wired with Null backends (ECS 10k entities × 30 archetypes, render-graph edges, physics N steps vs golden, audio bus/voice stealing, save/load deep-compare) | `tests/integration/` · `integration` | per-PR smoke subset; full nightly 15–30 min |
| replay | fixed seed + input script + fixed step ⇒ state hash | `tests/replays/` · `replay` | ≤ 600 frames per run |
| image | golden captures (CPU reference / GPU backends / stereo) | `tests/golden/` · `image` | — |
| gpu / perf | validation-layer runs, bench | gates `gpu_validation`, `perf` | nightly on hardware (tier3) |

- **No mocking engine internals.** Seams are real interfaces with production Null implementations: `NullRenderer`
  (accepts all commands, counts, hashes), `NullAudio` (bus routing, voice counts), scripted `InputSnapshot` streams,
  `NullXRBackend`, `MockClock`, seeded `PCG32`. They ship in dev builds and have their own tests.
- Inject dependencies (`World&`, `IAudio&`, `IRenderer&`); no singletons, service locators or function-`static` state in
  testable code (they couple tests and break parallel ctest).
- Red → Green → Refactor for new logic; characterization test first when touching existing behaviour (brown-field).

## 2. Harness: M0 zero-dependency → GoogleTest (M1, by ADR)

M0 builds hermetically with `engine_test.h` (`TEST_CASE("unit/<module>/<name>")`, `CHECK`, `CHECK_EQ`, `REQUIRE`; the name prefix is
the CTest label). From M1 an ADR may adopt GoogleTest: add `"gtest"` (and `"benchmark"` tier2+) to `vcpkg.json`, keep
existing `engine_test.h` executables running, and register new suites:

```cmake
find_package(GTest CONFIG REQUIRED)
include(GoogleTest)
add_executable(test_assets unit/assets/test_ddc.cpp unit/assets/test_cook_graph.cpp)
target_link_libraries(test_assets PRIVATE engine_systems GTest::gtest_main)
gtest_discover_tests(test_assets TEST_PREFIX "unit." PROPERTIES LABELS "unit" DISCOVERY_MODE PRE_TEST)
add_executable(test_assets_degenerate unit/assets/test_assets_degenerate.cpp)
target_link_libraries(test_assets_degenerate PRIVATE engine_systems GTest::gtest_main)
gtest_discover_tests(test_assets_degenerate TEST_PREFIX "degenerate." PROPERTIES LABELS "degenerate" DISCOVERY_MODE PRE_TEST)
```

Arrange / Act / Assert visibly separated; a fresh fixture (fresh `World`) per test; death tests only for documented
`*_or_fatal` APIs (fallible APIs are tested through their `Result<T>` error); `TEST_P` sweeps for quantisers.

## 3. Degenerate-input catalogue (mandatory for every numeric / container API)

| Class | Values |
| --- | --- |
| Zero | `0`, `0.0f`, `{}` (default-constructed) |
| Empty | empty container, empty string, null span |
| Null | `nullptr`, invalid handle, dangling weak reference / stale `Handle<Tag>` |
| NaN / Inf | `NaN`, `+Inf`, `-Inf`, `-0.0f` |
| Overflow | `INT_MAX`, `INT_MIN`, `SIZE_MAX`, `FLT_MAX` |
| Negative | `-1`, `-0.001f` on unsigned-expected inputs |
| Boundary | `size-1`, `size`, `size+1` |
| Large | 10M-element container, 4 GB allocation request |

An API that does not handle these is incomplete. Each API picks exactly one documented policy — return
`make_error(ErrorCode::InvalidArgument, "<what>")`, clamp to the valid range, or `DEV_ASSERT` — and its test proves that policy:

```cpp
#include <engine/core/allocator.h>
#include "engine_test.h"

TEST_CASE("degenerate/core/linear_zero_size_rejected") {
  alignas(16) std::byte backing[1024];
  engine::core::LinearAllocator a{std::span<std::byte>(backing)};
  auto r = a.allocate(0, 16, engine::core::AllocTag::Core);
  REQUIRE(!r.has_value());
  CHECK_EQ(r.error().code, engine::core::ErrorCode::InvalidArgument);
}
```

## 4. GPU validation gate

Linux / lavapipe (Mesa software Vulkan, 1.3 conformant):

```sh
sudo apt-get install -y mesa-vulkan-drivers vulkan-validationlayers vulkan-tools
export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/lvp_icd.x86_64.json     # pin lavapipe (VK_ICD_FILENAMES is the old name)
export VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation
export VK_LAYER_SETTINGS_PATH="$PWD/build/vk_layer_settings.txt"
engine_app --backend vulkan --headless --frames 120 --validation-log build/gpu_validation.log
```

`build/vk_layer_settings.txt` (written by `scripts/verify.py` after probing the layer version):

```
khronos_validation.validate_sync = true
khronos_validation.report_flags = error,warn
khronos_validation.debug_action = VK_DBG_LAYER_ACTION_LOG_MSG
khronos_validation.log_filename = build/gpu_validation.log
```

Older layer packages spell the sync switch `khronos_validation.enables = VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT`;
the programmatic path is `VK_EXT_layer_settings` (`VK_EXT_validation_features` is deprecated). Because settings spellings
move, the gate first runs a **canary**: `engine_app --backend vulkan --validation-canary` submits one deliberate
write-after-write without a barrier and MUST produce `SYNC-HAZARD`; no hazard ⇒ sync validation is off ⇒ gate FAILS.

```cpp
// engine/rhi/src/vulkan/instance.cpp (engine_systems) — sync validation without env vars.
#include <vulkan/vulkan.h>

VkResult create_validated_instance(const VkApplicationInfo& app, VkInstance* out) {
  static const VkBool32 kTrue = VK_TRUE;
  static const VkLayerSettingEXT kSettings[] = {
      {"VK_LAYER_KHRONOS_validation", "validate_sync", VK_LAYER_SETTING_TYPE_BOOL32_EXT, 1, &kTrue},
  };
  VkLayerSettingsCreateInfoEXT layer_settings{};
  layer_settings.sType = VK_STRUCTURE_TYPE_LAYER_SETTINGS_CREATE_INFO_EXT;
  layer_settings.settingCount = 1;
  layer_settings.pSettings = kSettings;
  const char* layers[] = {"VK_LAYER_KHRONOS_validation"};
  const char* extensions[] = {VK_EXT_LAYER_SETTINGS_EXTENSION_NAME, VK_EXT_DEBUG_UTILS_EXTENSION_NAME};
  VkInstanceCreateInfo ci{};
  ci.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;
  ci.pNext = &layer_settings;
  ci.pApplicationInfo = &app;
  ci.enabledLayerCount = 1;
  ci.ppEnabledLayerNames = layers;
  ci.enabledExtensionCount = 2;
  ci.ppEnabledExtensionNames = extensions;
  return vkCreateInstance(&ci, nullptr, out);
}
```

Windows / WARP: `IDXGIFactory4::EnumWarpAdapter` → `D3D12CreateDevice`; enable `ID3D12Debug::EnableDebugLayer()` before
device creation (debug-layer DLL from the Agility SDK redist or the "Graphics Tools" optional feature — probe on the
runner). Break on severity only under a debugger; in CI, drain and count:

```cpp
// engine/rhi/src/d3d12/info_queue.cpp — called once per frame and at shutdown.
#include <d3d12.h>
#include <d3d12sdklayers.h>
#include <cstdio>
#include <cstdlib>

unsigned drain_info_queue(ID3D12InfoQueue* q, std::FILE* log, bool debugger_attached) {
  if (debugger_attached) {
    q->SetBreakOnSeverity(D3D12_MESSAGE_SEVERITY_CORRUPTION, TRUE);
    q->SetBreakOnSeverity(D3D12_MESSAGE_SEVERITY_ERROR, TRUE);
  }
  unsigned errors = 0;
  const UINT64 n = q->GetNumStoredMessages();
  for (UINT64 i = 0; i < n; ++i) {
    SIZE_T len = 0;
    if (FAILED(q->GetMessage(i, nullptr, &len))) continue;
    auto* msg = static_cast<D3D12_MESSAGE*>(std::malloc(len));   // cold path: validation builds only
    if (msg && SUCCEEDED(q->GetMessage(i, msg, &len))) {
      const bool corrupt = msg->Severity == D3D12_MESSAGE_SEVERITY_CORRUPTION;
      if (corrupt || msg->Severity == D3D12_MESSAGE_SEVERITY_ERROR) {
        ++errors;
        std::fprintf(log, "D3D12 %s: %s\n", corrupt ? "CORRUPTION" : "ERROR", msg->pDescription);
      }
    }
    std::free(msg);
  }
  q->ClearStoredMessages();
  return errors;
}
```

On device removal, dump DRED breadcrumbs (`ID3D12DeviceRemovedExtendedDataSettings1` enabled before device creation) into
the log. macOS: there is no software Metal rasterizer; Metal API validation (`MTL_DEBUG_LAYER=1`, plus
`MTL_SHADER_VALIDATION=1`) runs only where `MTLCreateSystemDefaultDevice()` returns a device — hosted macOS runners may
not expose one (probe at build time). Pass condition (all backends): app exit 0 AND zero log lines matching
`Validation Error|SYNC-HAZARD|D3D12 ERROR|CORRUPTION`; a missing log file is a FAIL.

Frame-graph debugging aids (required once `frame-graph-and-gpu-driven` lands): dump passes/edges/queues/aliasing buckets
as JSON and diff across frames; assert no transient is read before its first write and every aliased resource gets an
aliasing barrier; a deterministic mode serialises all passes onto one queue in topological order (bug persists ⇒ logic,
vanishes ⇒ missing edge/race); per-pass GPU timestamps keyed by pass name, regression-gated per pass.

## 5. Golden images, bless workflow, stereo

- `verify_image_diff` SSIM on luma `Y = 0.299R + 0.587G + 0.114B`, 11×11 Gaussian window σ = 1.5,
  `C1 = (0.01·255)²`, `C2 = (0.03·255)²`, mean over valid windows; images < 11 px use one global window. Thresholds
  live in `tests/golden/thresholds.json` (`visual.ssim_min` 0.99 at M0). It also reports mean CIEDE2000 and max channel
  difference. FLIP is not reimplemented: `verify.py` runs a host `flip` CLI (`pip install flip-evaluator`,
  `flip -r ref.png -t test.png`) when `host-capabilities.tools.flip_cli` is true and records `flip_mean` in evidence.
- Legacy-calibrated limits for GPU goldens: fail if FLIP mean > 0.05 or > 1% of pixels exceed the per-pixel tolerance;
  SSIM is acceptable for LDR only, FLIP/ΔE2000 for HDR.
- Goldens are per backend and platform (`tests/golden/<backend>/<scene>.ppm`), never shared between CPU reference, lavapipe,
  WARP and hardware. Test scenes use a stable-frame policy: TAA and temporal noise off, fixed seed, fixed camera path.
- Bless: `python3 scripts/verify.py --milestone <ID> --bless visual` rewrites the golden from the current capture; only
  for an intended change, in its own commit whose message states why, reviewed by the bound qa role. Failing diffs are
  kept 30 days as CI artefacts; goldens are permanent.
- Stereo (`xr_stereo`): `engine_app --headless --xr null --frames 60 --capture-stereo build/capture/left.ppm
  build/capture/right.ppm`; `NullXRBackend` renders both eyes from IPD-offset `Pose6DoF`s; each eye SSIM ≥
  `xr_stereo.ssim_min` vs its golden AND eyes differ (max channel diff ≥ `min_eye_max_channel_diff`, i.e. disparity > 0).
  With Monado (`XR_MND_headless`, simulated HMD) the same capture runs through a real OpenXR session;
  `XR_EXT_conformance_automation` drives scripted controller input.

## 6. Sanitizers, suppressions, static analysis

| Preset | Flags | When |
| --- | --- | --- |
| `asan` | `-fsanitize=address,undefined -fno-omit-frame-pointer -fno-sanitize-recover=all` | every PR, unit + integration |
| `tsan` | `-fsanitize=thread -fno-omit-frame-pointer` (separate build; never combined with ASAN) | every PR touching jobs; nightly all |
| MSAN | Clang/Linux only, all deps instrumented | nightly where supported (tier3) |

Unsupported sanitizer on the host ⇒ gate FAILS with the reason. Suppressions live in `tests/sanitizers/{asan,lsan,tsan}.supp`,
wired via `ASAN_OPTIONS=suppressions=tests/sanitizers/asan.supp` (likewise `LSAN_OPTIONS`, `TSAN_OPTIONS`); UBSAN gets none
(non-recoverable build: fix the code). Every entry is audited — one metadata comment directly above each rule:

```
# owner=audio reason="third-party decoder leaks one table at dlopen" expires=2027-03-31 adr=ADR-0012
leak:libthirdparty_decoder.so
```

`tools/validators/suppression_lint.py` (stdlib) fails on: a rule without the comment, missing owner/reason/expires,
`expires` in the past, a rule matching an engine symbol (`engine::`). The count of rules is the `sanitizer_suppressions`
ratchet metric. Static analysis: the M0 `.clang-tidy` (`bugprone-*, performance-*, cert-*, cppcoreguidelines-*,
modernize-*, readability-*`, minus trailing-return, identifier-length, magic-numbers; `WarningsAsErrors:
bugprone-*,performance-*,cert-*`) on changed files per PR; zero new warnings on touched files; old ones are a ratchet ledger.

## 7. Profiling instrumentation

- `PROFILE_SCOPE("name")` (M0 `engine/core/profile.h`): compiled out unless `ENGINE_PROFILE=1`; then an RAII zone writes
  `{name, begin_ns, end_ns, depth}` into a fixed 4096-entry ring (no allocation); `ENGINE_TRACY=1` additionally expands to
  Tracy `ZoneScopedN(name)`. Names are string literals. Every system tick and render pass has a zone.
- GPU: timestamp queries per pass (`vkCmdWriteTimestamp2`, D3D12 `EndQuery(D3D12_QUERY_TYPE_TIMESTAMP)` +
  `ResolveQueryData`), read back `FRAMES_IN_FLIGHT` frames later; Tracy GPU zones or PIX events (`PIXBeginEvent`) carry
  the same pass names. PIX/RenderDoc/vendor captures are manual diagnosis tools, never gate inputs.
- Memory: per-`AllocTag` current and peak bytes exported into `build/perf.json`.
- Hitches: log every frame with `frame_ms > 1.5 × rolling average` with its zone trace; report p99.9 and p99.99.

## 8. Frame budget and latency

Frame budget `B = 1000 / target_fps` ms (30 → 33.333, 60 → 16.667, 90 → 11.111, 120 → 8.333, 144 → 6.944).
CPU frame N overlaps GPU frame N−1, so the CPU critical path and the GPU frame are each ≤ B. Reference split (legacy,
60 Hz, scale by `B / 16.667`):

| Stage | 60 Hz ms | Share |
| --- | --- | --- |
| Simulation (gameplay, physics, AI) | 2.0 | 12% |
| Render prep (culling, sort, command build) | 4.0 | 24% |
| GPU render (opaque, shadows, transparents) | 6.0 | 36% |
| GPU post (TAA/upscale/tonemap/bloom) | 2.0 | 12% |
| Present + driver | 2.0 | 12% |
| Slack (never filled) | 0.67 | 4% |

`FRAMES_IN_FLIGHT` (2–3 frame-resource sets) controls resource reuse; the **maximum queued frame latency** controls
responsiveness and is capped separately (waitable swapchain / max-frame-latency API / fence policy): latency mode ≤ 1
completed frame waiting for present, throughput mode 2 only when captures show starvation; never a third merely because
three resource sets exist — each queued frame costs one refresh interval (16.67 ms at 60 Hz, 8.33 ms at 120 Hz).
Instrument `device_event→tick`, `tick→submit`, `submit→GPU start`, `GPU end→present`, `present→scanout` separately
(headless runs measure through `submit`; the rest needs hardware). Input is sampled just in time, after the frame-slot
wait and pacing, immediately before each simulation tick.

## 9. Perf gate (`perf`)

`engine_app --headless --bench 600 --json build/perf.json` → keys `frame_ms` (array), `p50`, `p99`, `hot_path_allocs`,
`timings_ms` (object), `memory_peak_bytes` (per tag). Pass: `p99 ≤ profile.performance.frame_budget_ms`,
`hot_path_allocs == 0`, and, when `tests/perf/baseline.json` exists, NOT (`p < 0.05` AND
`(median_new − median_base) / median_base > 0.05`). Frame times are not normal ⇒ Mann-Whitney U (one-sided, "candidate
slower"): `U = R₁ − n₁(n₁+1)/2` with `R₁` the rank sum of the candidate in the pooled sample (ties get mean ranks),
`μ = n₁n₂/2`, `σ = √( n₁n₂/12 · ((n+1) − Σ(t³−t)/(n(n−1))) )`, `z = (U − μ − 0.5)/σ`, `p = ½·erfc(z/√2)`.

```python
import math

def mann_whitney_u(baseline, candidate):
    """One-sided H1: candidate frame times are larger. Returns (U, p). Matches scipy asymptotic+continuity."""
    n1, n2 = len(candidate), len(baseline)
    if n1 == 0 or n2 == 0:
        raise ValueError("empty sample")
    pooled = sorted([(v, 0) for v in candidate] + [(v, 1) for v in baseline])
    ranks, tie_term, i = [0.0] * len(pooled), 0.0, 0
    while i < len(pooled):
        j = i
        while j + 1 < len(pooled) and pooled[j + 1][0] == pooled[i][0]:
            j += 1
        for k in range(i, j + 1):
            ranks[k] = (i + j + 2) / 2.0
        tie_term += (j - i + 1) ** 3 - (j - i + 1)
        i = j + 1
    u1 = sum(r for r, (_, g) in zip(ranks, pooled) if g == 0) - n1 * (n1 + 1) / 2.0
    n = n1 + n2
    sigma = math.sqrt(n1 * n2 / 12.0 * ((n + 1) - tie_term / (n * (n - 1))))
    if sigma == 0.0:
        return u1, 1.0
    z = (u1 - n1 * n2 / 2.0 - 0.5) / sigma
    return u1, 0.5 * math.erfc(z / math.sqrt(2.0))
```

Per-frame samples are autocorrelated, so p alone over-alarms; the 5% median floor is what keeps the gate honest. Bless a
new baseline with `--bless perf` only on the reference host class recorded in the baseline; PC numbers never stand in
for console numbers. Micro-benchmarks (Google Benchmark, tier2+) guard allocators, math and hot functions.

## 10. CI matrix

```yaml
name: engine-gates
on: [push, pull_request]
jobs:
  linux:
    runs-on: ubuntu-24.04
    strategy:
      fail-fast: false
      matrix:
        lane: [main, sanitizers, tsan]
    env:
      VCPKG_BINARY_SOURCES: "clear;files,${{ github.workspace }}/.vcpkg-cache,readwrite"
    steps:
      - uses: actions/checkout@v4
      - uses: actions/cache@v4
        with:
          path: .vcpkg-cache
          key: vcpkg-${{ runner.os }}-${{ hashFiles('vcpkg.json') }}
      - run: sudo apt-get update && sudo apt-get install -y ninja-build mesa-vulkan-drivers vulkan-validationlayers vulkan-tools
      - run: echo "VCPKG_ROOT=$VCPKG_INSTALLATION_ROOT" >> "$GITHUB_ENV"
      - run: VK_DRIVER_FILES=/usr/share/vulkan/icd.d/lvp_icd.x86_64.json vulkaninfo --summary
      - name: select milestone and gates
        run: |
          python3 - "${{ matrix.lane }}" >> "$GITHUB_ENV" <<'PY'
          import json, sys
          ms = json.load(open(".engine/milestones.json"))["milestones"]
          m = ([x for x in ms if x["status"] in ("done", "in_progress")] or ms[:1])[-1]
          lane = sys.argv[1]
          sel = [g for g in m["gates"] if g not in ("sanitizers", "tsan")] if lane == "main" else [g for g in m["gates"] if g == lane]
          print(f"M={m['id']}")
          print(f"G={','.join(sel)}")
          PY
      - if: env.G != ''
        run: python3 scripts/verify.py --milestone "$M" --gates "$G" --json-out build/verify.json
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: evidence-${{ strategy.job-index }}
          path: |
            build/verify.json
            build/capture/
            build/gpu_validation.log
            build/perf.json
```

- Windows job (`windows-2022`, when D3D12 is a target): same steps with the MSVC environment (`vcvarsall.bat x64`) and
  `--gates configure,build,unit,gpu_validation` (WARP). macOS job: `--gates configure,build,unit,sanitizers`.
- vcpkg binary caching: the `x-gha` provider is obsolete (since 2025-06); use a `files` cache restored by
  `actions/cache` (above) or NuGet/GitHub Packages. Pin actions by commit SHA in production repos.
- Merge is gated on lint, build, unit, sanitizers; nightly adds full integration, cook, perf on hardware (tier3).
  The builder's own `scripts/verify.py` run is the evidence of record; CI re-proves it per OS.

## Forbidden in this domain

| Pattern | Why | Use instead |
| --- | --- | --- |
| Mocking engine internals | tests green, production red | Null backends + real interfaces |
| Skipping a gate the host cannot run, or reporting it green | hides barrier/sync bugs until QA | FAIL with reason; fallback ladder via ADR |
| `VK_EXT_validation_features` for sync validation | deprecated path | `VK_EXT_layer_settings` / `vk_layer_settings.txt` + canary |
| Break-on-severity in unattended CI | breakpoint exception kills the run without a report | count + log; break only under a debugger |
| Suppression without owner/reason/expiry | rots silently | audited suppression file + lint + ratchet |
| Blessing goldens or baselines in the same unreviewed change that moved them | regression laundered into the reference | separate bless commit with justification + qa review |
| Comparing means of frame times / single-run A-B | noise and tails hide hitches | Mann-Whitney U + median floor + p99 |
| Sharing goldens across backends/platforms | false failures or masked bugs | per-backend goldens |
| `std::chrono::system_clock::now()` / unseeded RNG in tests | non-reproducible | `MockClock`, seeded `PCG32` |
| Editing host hooks or using `--no-verify` | bypasses host process | obey hooks; fix the cause |

## Fallback ladder

| Rung | Verification backend | Trigger (3 consecutive failing attempts) | Lost |
| --- | --- | --- | --- |
| 0 | lavapipe + sync validation | — | — |
| 1 | lavapipe core validation (sync gap recorded as a debt ADR) | `gpu_validation` fails on layer-internal sync-validation errors/crashes not attributable to engine code, or the canary cannot be made to fire on the host's layer version | automatic hazard detection; frame-graph edges then rely on review + serialized-queue mode |
| 2 | CPU reference renderer only (GPU gate must be restored before M_FINAL) | lavapipe unavailable or crashing on the host (`gpu_validation` cannot start) | all GPU API validation; `M_FINAL` stays blocked until rung 0 or 1 is restored |

## Milestone acceptance

Unit tests (prefix-labelled; Python ones run via `scripts/verify.py --selftest` and the validators' `--selftest`):
- `unit/verify/mann_whitney`: identical samples ⇒ p ≥ 0.05; all-tied samples ⇒ σ = 0 ⇒ p = 1; shifted 600-sample normal
  (+0.3 ms) ⇒ p < 0.05; empty input ⇒ `ValueError`; n = 1 each ⇒ finite p.
- `degenerate/image/ssim`: identical ⇒ 1.0; 1×1 and 10×10 images (global window); size mismatch ⇒ error; maxval ≠ 255,
  0×0 and 16385-wide PPM ⇒ parse errors; NaN-free output for constant images.
- `unit/verify/validation_log_scan`: lines with `Validation Error`, `SYNC-HAZARD`, `D3D12 ERROR`, `CORRUPTION` counted;
  empty log ⇒ 0; missing log ⇒ FAIL; warning-only log ⇒ 0.
- `unit/verify/suppression_lint`: missing owner, expired date (yesterday), malformed date, engine symbol ⇒ errors; valid
  entry expiring today ⇒ ok.
- `unit/verify/frame_budget`: `1000 / target_fps` for 30, 60, 90, 120, 144, 240; `target_fps` 0 or < 30 ⇒ usage error.
- `integration/gpu_validation_canary`: the canary run produces ≥ 1 `SYNC-HAZARD` (proves sync validation is live).

Gates: `configure`, `build`, `unit`, `sanitizers`, `tsan`, `replay` (two runs + `--threads 1`, hashes equal), `visual`,
`gpu_validation` (0 matching lines, exit 0), `xr_stereo` when `xr_mode ≠ none`, `perf` (p99 ≤ `1000 / target_fps`;
U-test rule above), `ratchet` in brown-field. Evidence `.engine/evidence/<ID>.json` carries `gpu_validation_errors = 0`,
`sanitizer_errors = 0`, `ssim_min`, `flip_mean`, `timings_ms`.

## Host cooperation

- `role_bindings["verification-profiling-and-ci"]` names the host qa/build role; the builder delegates harness, CI and
  validator code to it as a subagent with this file as the brief, but always runs `scripts/verify.py` itself.
- Load every host path rule whose glob matches `tests/`, `tools/validators/`, `scripts/` before writing; stricter wins;
  host Definition of Done and host `commands.test` (via `host-conventions.json`) join the gates.
- Bless commits go to the bound qa review role; perf baselines to the performance role. No content capability roles.

## Sources (verified 2026-12)

- Mesa 26.0 / lavapipe — https://docs.mesa3d.org/relnotes/26.0.0.html
- Sync validation (`validate_sync`, `VK_EXT_layer_settings`) — https://github.com/KhronosGroup/Vulkan-ValidationLayers/blob/main/docs/syncval_usage.md ; layer settings file — https://sources.debian.org/src/vulkan-validationlayers/1.4.341.0-1/docs/syncval_usage.md
- D3D12 debug layer / `ID3D12InfoQueue` / WARP — https://learn.microsoft.com/windows/win32/direct3d12/understanding-the-d3d12-debug-layer ; DRED — https://learn.microsoft.com/windows/win32/direct3d12/use-dred
- Metal API validation env vars — https://developer.apple.com/documentation/xcode/validating-your-apps-metal-api-usage (hosted-runner GPU availability: probe at build time)
- SSIM — Wang et al. 2004, https://doi.org/10.1109/TIP.2003.819861 ; FLIP — https://github.com/NVlabs/flip , https://pypi.org/project/flip-evaluator/
- Mann-Whitney U — Mann & Whitney 1947, https://doi.org/10.1214/aoms/1177730491
- Sanitizers — https://clang.llvm.org/docs/AddressSanitizer.html , https://clang.llvm.org/docs/ThreadSanitizer.html
- Tracy — https://github.com/wolfpld/tracy (version: pin in the vcpkg baseline, probe at build time)
- vcpkg binary caching (`x-gha` obsolete) — https://devblogs.microsoft.com/cppblog/whats-new-in-vcpkg-june-2025/
- OpenXR 1.1, Monado `XR_MND_headless`, CTS automation — https://registry.khronos.org/OpenXR/specs/1.1-khr/html/xrspec.html , https://monado.freedesktop.org/
