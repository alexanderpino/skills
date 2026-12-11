# Evolutionary seams and M0

M0 is the compiled walking skeleton `init` copies from `assets/m0_skeleton/`: every layer exists, every
seam has a Null or CPU backend, every gate runs headless, and nothing in it needs a third-party
dependency. Later milestones replace backends behind seams; they never restructure the layers.

## 1. One-way CMake layering

| rank | target | folders compiled | contains at M0 |
| --- | --- | --- | --- |
| 0 | `engine_pal` | `engine/platform/` | OS, compiler and architecture detection; clock, file, memory, debug output, headless window; own error type |
| 1 | `engine_core` | `engine/core/` | assert tiers, tagged allocator seam, generational handles, strong ids, result helpers, hashing |
| 2 | `engine_systems` | `engine/input/`, `engine/renderer/`, `engine/audio/`, `engine/xr/` | input seam, CPU reference renderer, Null audio, `NullXRBackend` |
| 3 | `engine_world` | `engine/ecs/`, `engine/sim/` | world storage, `WorldPosition` (LWC seam), fixed timestep, render extraction |
| 4 | `engine_app` | `game/src/` | headless host executable: `--headless`, `--frames`, `--seed`, `--input-script`, `--print-hash`, `--capture`, `--bench` |

Invariants:
- A target links only equal or **lower** ranks. `cmake/EngineLayering.cmake` registers each target
  with `engine_add_layer(<target> RANK <n>)` and `engine_validate_layering()` fails **configure** on an
  upward link, including links hidden in generator expressions.
- Platform `#if`/`#ifdef` on OS, compiler or architecture macros live **only** in `engine/platform/`.
  `engine/platform/include/engine/platform/platform.h` is the one header that inspects predefined
  macros and republishes them as `constexpr` values; `tools/validators/layering_lint.py` fails on a raw
  macro anywhere else.
- `engine_pal` does not depend on `engine_core`: it carries its own `pal::PalError` and its own
  `std::expected` spelling, so the bottom layer stays replaceable per platform.
- Headers live at `engine/<module>/include/engine/<module>/*.h`; includes are spelled
  `#include "engine/<module>/<file>.h"` so a host path rule written for `engine/<module>/` matches.
- Build switches are compile definitions with explicit 0/1 values (`ENGINE_LARGE_WORLD`,
  `ENGINE_HOT_PATH_GUARD`, `ENGINE_PROFILE`, `ENGINE_TRACY`); a missing definition is a compile error.

## 2. Headers per layer (as shipped in `assets/m0_skeleton/`)

| target | headers |
| --- | --- |
| `engine_pal` | `platform.h`, `pal_error.h`, `expected.h`, `clock.h`, `file.h`, `memory.h`, `debug.h`, `window.h` under `engine/platform/include/engine/platform/` |
| `engine_core` | `assert.h` (`DEV_ASSERT`, `SHIP_ASSERT`, `FATAL_ASSERT`), `allocator.h`, `handle.h` (`Handle<`), `strong_id.h` (`StrongID<`), `result.h`, `hash.h`, `macros.h` under `engine/core/include/engine/core/` |
| `engine_systems` | LAYER2_HEADERS |
| `engine_world` | LAYER3_HEADERS |
| `engine_app` | LAYER4_FILES |

## 3. Seams

**Action-based input and context stack.** Device events carry an OS timestamp and go into an event
queue. A context stack (gameplay, menu, text entry, pushed and popped by game state) maps raw events
to actions; the top context that consumes an action wins. Immediately before each simulation tick, the
queue is consumed up to the tick's cutoff time into one immutable `InputSnapshot`: sampled just in
time, never at the top of the frame. Action value types: `Bool`, `Axis1D`, `Axis2D`, `Pose6DoF`. The
snapshot is trivially copyable and bit-serializable; replay files are sequences of snapshots, and the
snapshot's bytes are part of the replay hash. Haptics run the other way: the sim emits haptic requests
into the extracted frame, presentation plays them; they are never sim input.

**Null backends.** Every system seam has a backend that runs with no device: headless window, CPU
reference renderer writing PPM, Null audio sink, `NullXRBackend` producing deterministic stereo from a
scripted head pose. They are not mocks: they are the backends the gates run on, forever.

**LWC seam.** Simulation positions are `WorldPosition`: `float` with `ENGINE_LARGE_WORLD=OFF`
(`bounded_fp32`), `double` with `ENGINE_LARGE_WORLD=ON` (`large_world_64bit`). Rendering always
receives camera-relative float32. Switching the axis is a rebuild with one option flipped, not a rewrite.

**Sim-vs-render extraction boundary.** The sim steps at `sim_tick_hz` with a fixed-timestep
accumulator; after the last tick of a frame, an extraction pass copies what the renderer, audio and
haptics need into a frame-owned snapshot. The renderer never reads ECS storage, and the sim never waits
on the renderer. Interpolation between the last two extracted states uses
`alpha = accumulator / dt`. This boundary is what lets jobs, rollback and a GPU backend arrive later
without touching game code.

## 4. M0 gates

M0 gates: `configure`, `build`, `unit`, `sanitizers`, `replay`, `asset_lint`, `visual`; plus `tsan`
when the host probe reports TSAN, and `xr_stereo` when `xr_mode != none`. `gpu_validation` is not an M0
gate (there is no GPU backend yet); it arrives with the first milestone that adds one, and `perf`
arrives with the vertical-slice milestones. Gate definitions live in the target's `scripts/verify.py`.

## 5. Handoff rule

```
python3 scripts/verify.py --milestone M0                  # repeat until exit 0; fix code, never the gate
python3 scripts/architect_ctl.py record-m0 --root .       # add --commit-approved only after approval
```

1. Build M0 until `verify.py --milestone M0` exits 0. Exit 1 is a failing gate: read
   `.engine/evidence/M0.json` and the gate log, fix the cause. Exit 2 is a contract error: run
   `architect_ctl.py validate --root .` first.
2. `record-m0` re-checks that `.engine/evidence/M0.json` is a passing run at the current HEAD, marks M0
   `done`, and commits per the host commit policy: `commit_policy: ask` without `--commit-approved`
   ⇒ exit 1, nothing changed. Hooks run; `--no-verify` is never used.
3. **Hand off: invoke `engine-builder`.** The architect never starts M1.

Blessing goldens (`verify.py --milestone M0 --bless visual` / `--bless replay`) is allowed once, on the
first green run of an unmodified skeleton, and is logged in `.engine/progress.md`. Re-blessing to make a
failing gate pass is forbidden.

## 6. What M0 honestly does not have

- **No GPU backend.** The renderer is a CPU reference rasterizer; `gpu_validation` cannot run until a
  milestone adds a Vulkan or D3D12 backend (lavapipe/WARP then validate it headless).
- **No third-party dependencies.** `vcpkg.json` is present with `"dependencies": []`; SDL3, Jolt,
  Box2D, EnTT, miniaudio and the rest arrive at M1+ by ADR. The test harness is in-repo; GoogleTest comes
  later by ADR.
- **PPM, not PNG, goldens.** PPM needs no codec; PNG goldens need a decoder dependency.
- **SSIM + CIEDE2000, not full FLIP.** `tools/validators/verify_image_diff/` computes SSIM and a
  CIEDE2000 colour-difference statistic. Neither is perceptual FLIP; a FLIP CLI is used only when the
  host probe finds one (`tools.flip_cli`).
- **No jobs, no streaming, no networking.** Single-threaded fixed step; the seams exist so those land
  without moving layers.
- **No real content.** Assets come from `tools/asset-pipeline/procedural_assets.py`; providers bind later
  (`references/capability-and-skill-discovery.md`).
