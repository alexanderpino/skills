# __ENGINE_NAME__

M0 walking skeleton: every layer of the engine exists, links in rank order, runs headless and is
verified by the same gates later milestones use. There are no third-party dependencies at M0;
`vcpkg.json` is an empty manifest that M1 extends (add a `builtin-baseline` when the first
dependency lands).

## Build and test

Requirements: CMake >= 3.28, Ninja, a C++23 compiler (tested: GCC 13.3, Clang 18.1; MSVC untested), Python >= 3.9
for the tools. Probe/verify other compiler versions at build time.

```sh
cmake --preset ci && cmake --build --preset ci && ctest --preset ci
./build/ci/bin/engine_app --headless --frames 600 --seed 1234 \
    --input-script tests/replays/smoke.input --print-hash
python3 scripts/verify.py --milestone M0 --gates configure,build,unit,replay,asset_lint,visual,xr_stereo,perf,ratchet
```

| preset | config | purpose |
| --- | --- | --- |
| `dev` | Debug | day-to-day; hot-path allocation guard ON |
| `ci` | RelWithDebInfo | gates; `ENGINE_WARNINGS_AS_ERRORS=ON` (`-Werror` / `/WX`); guard ON |
| `asan` | Debug | `ENGINE_SANITIZE=address,undefined`, `-fno-sanitize-recover=all`; guard OFF (it replaces `operator new`) |
| `tsan` | Debug | `ENGINE_SANITIZE=thread`; guard OFF |
| `release` | Release | `ENGINE_CONFIG_DEV=0`: `DEV_ASSERT` compiles out; guard OFF |

CTest labels: `unit`, `degenerate`, `integration`, `replay`, `image`, `threading`
(`ctest --preset ci -L "unit|degenerate"`).

## Layers

A target may link only targets of equal or lower rank. `engine_validate_layering()` in
`cmake/EngineLayering.cmake` fails the configure step on an upward link, and
`tools/validators/layering_lint.py` checks `#include` direction and platform `#if` leaks in source.

| rank | target | folders | contents |
| --- | --- | --- | --- |
| 0 | `engine_pal` | `engine/platform/` | OS/compiler/arch detection (the only place for platform `#if`), clock, file, headless surface, debug break, aligned memory, `engine::expected` (std or polyfill) |
| 1 | `engine_core` | `engine/core/` | asserts (DEV/SHIP/FATAL), `Result`, handles, strong ids, linear allocator, hot-path guard, mock clock, PCG32, FNV-1a state hasher, profile zones |
| 2 | `engine_systems` | `engine/input/`, `engine/renderer/`, `engine/audio/`, `engine/xr/` | input contexts + quantised snapshots, CPU reference rasterizer + PPM, null audio, null XR backend |
| 3 | `engine_world` | `engine/ecs/`, `engine/sim/` | SoA world, camera-relative positions, fixed timestep, render extraction |
| 4 | `engine_app` | `game/src/` | headless host executable |

## engine_app

`--headless` is required at M0. Flags: `--frames N`, `--seed S`, `--input-script F`, `--print-hash`,
`--threads N`, `--capture F`, `--xr null`, `--capture-stereo L R`, `--bench N`, `--json F`,
`--backend null|cpu|vulkan|d3d12`, `--validation-log F`, `--warp`, `--d3d12-debug`, `--help`.
Exit codes: 0 ok, 1 runtime failure, 64 usage error or backend not compiled, 70 heap allocation
inside `HOT_PATH_SCOPE`.

The simulation advances exactly one fixed step per frame from a mock clock, so the state hash depends
only on seed, frame count and input script. `--threads` is validated and recorded in `--json` output;
M0 has no job system, so it does not change execution yet.

## Gates (`scripts/verify.py`)

`python3 scripts/verify.py --milestone <ID> [--root DIR] [--gates a,b] [--json-out PATH] [--bless visual|replay|xr_stereo|perf]`
reads the milestone's gates from `.engine/milestones.json` (or `--gates`), runs them, prints a table and
writes `.engine/evidence/<ID>.json`. The repository must be a git repository with a commit (the evidence
records the short HEAD SHA); otherwise the script exits 2. Exit 0 = all passed, 1 = a gate failed.

| gate | what runs |
| --- | --- |
| configure, build | `cmake --preset ci`, `cmake --build --preset ci` (zero warnings) |
| unit | `ctest --preset ci -L "unit|degenerate"` |
| sanitizers | `asan` preset configure + build + full ctest, 0 sanitizer reports |
| tsan | `tsan` preset, `ctest -L "unit|threading"` |
| replay | seed 1234 + `tests/replays/smoke.input`, 600 frames, three runs (one with `--threads 1`), compared with `tests/replays/smoke.hash` |
| asset_lint | `procedural_assets.py --out build/procedural`, then `asset_lint.py assets/raw build/procedural --json` |
| visual | 60-frame capture vs `tests/golden/m0_reference.ppm`, SSIM >= `tests/golden/thresholds.json` |
| gpu_validation | Vulkan run with the Khronos validation layer (sync validation via `build/vk_layer_settings.txt`) on lavapipe when its ICD is found; Windows: `--backend d3d12 --warp --d3d12-debug` |
| xr_stereo | null-XR stereo capture vs `m0_left.ppm` / `m0_right.ppm`, and the eyes must differ |
| perf | `--bench 600`: p99 <= frame budget (`profile.performance.frame_budget_ms`, else thresholds default); Mann-Whitney U vs `tests/perf/baseline.json` when present |
| ratchet | warnings, platform `#if` leaks, layering violations, failing tests, sanitizer suppressions <= baseline (`.engine/ratchet-baseline.json`, else `profile.brownfield.baseline`, else zero) |

Known M0 results, by design: `gpu_validation` FAILS because no GPU backend is compiled before M1
(`engine_app` exits 64 and the gate reports that reason); `tests/perf/baseline.json` does not exist
until someone runs `--bless perf` on a reference machine, so perf checks only the absolute budget.
`.engine/host-conventions.json` `config.build_cmd` / `config.test_cmd` replace the preset commands for
configure/build/unit in brown-field repositories.

Blessing: `--bless visual|xr_stereo|replay|perf` regenerates the golden images, the replay hash or the
perf baseline from the current build. Review the diff and commit it with the change that caused it.

## Image comparison

`verify_image_diff REF TEST [--ssim-min X] [--json OUT] [--expect-differ]` computes luma SSIM
(11x11 Gaussian window, sigma 1.5), mean CIEDE2000 and max channel difference for binary PPMs; exit 0
pass, 1 below threshold, 2 load/size error. NVIDIA FLIP is not reimplemented here: when a `flip`
command is on `PATH`, `verify.py` converts the captures to PNG, runs it and records `flip_mean` in the
evidence; its argument syntax differs between releases, so check it at build time. The CPU reference
renderer is integer fixed point, so captures are bit-identical across compilers; the SSIM headroom is
for GPU backends compared against the same goldens later.

## Content tools

- `tools/validators/asset_lint.py PATH... [--json]`: glTF 2.0 (accessor bounds, unit scale, +Y up
  heuristic, unit normals, MikkTSpace tangents for normal-mapped materials, <= 4 skin influences,
  index bounds, degenerate and non-manifold triangles, animation times), PNG with a
  `<file>.png.meta.json` sidecar (`color_space`, `usage`, `normal_y`), WAV (PCM 16/24 or float32,
  44.1/48 kHz, 1-2 channels), `.ttf/.otf`, OpenPBR JSON, MaterialX 1.39. Each diagnostic carries a
  `fix_hint` that tells the content provider how to re-export.
- `tools/asset-pipeline/procedural_assets.py --out DIR [--lint-with asset_lint.py] [--verify-deterministic]`:
  byte-identical calibration spheres, normal-mapped plane, skinned cylinder, sRGB/linear textures,
  font atlas and test tones. It is the procedural fallback for every content role.
- `tools/validators/layering_lint.py --root . [--json] [--baseline F]`: include direction and platform
  `#if` leaks outside `engine/platform/`.

## Configuration macros

Every engine target sees `ENGINE_CONFIG_DEV`, `ENGINE_HOT_PATH_GUARD`, `ENGINE_LARGE_WORLD`,
`ENGINE_PROFILE` and `ENGINE_TRACY` as 0/1 through the `engine_config` interface target;
`engine/core/macros.h` stops the build if one is missing, so a misconfigured target cannot silently
compile the wrong branch. `ENGINE_TRACY=ON` fails at configure time until Tracy is added at M1.

## Tokens

`__ENGINE_NAME__` (CMake project name, this title, the app banner) and `__ENGINE_SLUG__` (`vcpkg.json`
name, lowercase with hyphens) are replaced when the skeleton is copied into a new repository.

## Compiler notes

- `engine::expected` aliases `std::expected` when the standard library advertises
  `__cpp_lib_expected >= 202211L`; otherwise a polyfill with the same interface is used (for example
  Clang 18 with libstdc++ 13). The polyfill aborts in `value()` on error instead of throwing, matching
  the engine's no-exceptions rule. `ENGINE_FORCE_EXPECTED_POLYFILL` forces it for testing.
- Floating point: `-ffp-contract=off -fno-fast-math` (`/fp:strict` on MSVC) so replay hashes do not
  change with FMA contraction.
