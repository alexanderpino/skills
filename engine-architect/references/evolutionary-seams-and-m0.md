# Evolutionary seams and M0

M0 is the compiled walking skeleton `init` copies from `assets/m0_skeleton/`: every layer exists, every
seam has a Null or CPU backend, every gate runs headless, and nothing in it needs a third-party
dependency. Later milestones replace backends behind seams; they never restructure the layers.

## 1. One-way CMake layering

| rank | target | folders compiled | contains at M0 |
| --- | --- | --- | --- |
| 0 | `engine_pal` | `engine/platform/` | OS, compiler and architecture detection; clock, file, memory, debug output, headless window; own error type |
| 1 | `engine_core` | `engine/core/` | assert tiers, tagged allocator seam, handles, strong ids, hot-path allocation guard, profile zones, hashing |
| 2 | `engine_systems` | `engine/input/`, `engine/renderer/`, `engine/audio/`, `engine/xr/` | input seam, CPU reference renderer, Null audio, `NullXRBackend` |
| 3 | `engine_world` | `engine/ecs/`, `engine/sim/` | world storage, `WorldPosition` (LWC seam), fixed timestep, render extraction |
| 4 | `engine_app` | `game/src/` | headless host executable: `--headless`, `--frames`, `--seed`, `--input-script`, `--print-hash`, `--capture`, `--bench` |

Invariants (one-way layers; `#ifdef` only in `engine_pal`):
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
  `#include <engine/<module>/<file>.h>` (angle brackets, as every include in the skeleton) so a host
  path rule written for `engine/<module>/` matches.
- Build switches are compile definitions with explicit 0/1 values (`ENGINE_LARGE_WORLD`,
  `ENGINE_HOT_PATH_GUARD`, `ENGINE_PROFILE`, `ENGINE_TRACY`); a missing definition is a compile error.

## 2. Headers per layer (as shipped in `assets/m0_skeleton/`)

| target | headers |
| --- | --- |
| `engine_pal` | `platform.h`, `pal_error.h`, `expected.h`, `clock.h`, `file.h`, `memory.h`, `debug.h`, `window.h` under `engine/platform/include/engine/platform/` |
| `engine_core` | `assert.h` (`DEV_ASSERT`, `SHIP_ASSERT`, `FATAL_ASSERT`), `allocator.h` (tagged allocator seam), `handle.h` (`Handle<`), `strong_id.h` (`StrongID<`), `hot_path_guard.h` (`HOT_PATH_SCOPE` allocation counter), `profile.h` (`PROFILE_SCOPE`), `random.h`, `mock_clock.h`, `result.h`, `hash.h`, `macros.h` under `engine/core/include/engine/core/` |
| `engine_systems` | `engine/input/include/engine/input/input.h` (`InputEvent`, `ActionType`, `ActionMap`, `ContextStack`, `InputSnapshot`, `serialize`/`deserialize`, `HapticCommand`, `InputSystem`, `IInputBackend`, `NullInput`); `engine/renderer/include/engine/renderer/renderer.h` (`RenderSnapshot`, `IRenderer`, `NullRenderer`, `CpuReferenceRenderer`); `engine/audio/include/engine/audio/audio.h` (`IAudio`, `NullAudio`); `engine/xr/include/engine/xr/xr.h` (`IXRBackend`, `NullXRBackend`) |
| `engine_world` | `engine/ecs/include/engine/ecs/world.h` (`World`), `engine/ecs/include/engine/ecs/world_position.h` (`WorldPosition`, `SimScalar`); `engine/sim/include/engine/sim/fixed_timestep.h` (`FixedTimestep`), `engine/sim/include/engine/sim/extraction.h` (`extract_into`, `extract`, `interpolated_position`) |
| `engine_app` | `game/src/main.cpp`: `--headless --frames --seed --input-script --print-hash --threads --capture --capture-stereo --xr --bench --json --backend --warp --d3d12-debug --validation-log --help` |

## 3. Seams

**Action-based input and context stack.** Device events carry an OS timestamp and go into an event
queue. `ContextStack` (gameplay, menu, text entry, pushed and popped by game state) routes each control:
the topmost context that binds it consumes it. `InputSystem::sample(tick_time_ns)`, called immediately
before each simulation tick, consumes only events stamped at or before the tick time and snaps every
value to its wire quantization grid, producing one immutable `InputSnapshot`: sampled just in time,
never at the top of the frame. Action types: `Bool`, `Axis1D`, `Axis2D`, `Pose6DoF`. The snapshot is
trivially copyable and bit-serializable (`serialize`/`deserialize`); replays are sequences of snapshots,
so live play and replay see identical bits. Snapping is idempotent (quaternions use a canonical
smallest-three encoding, stable at near ties), so a held pose never drifts between ticks. Haptics run
the other way: the sim emits `HapticCommand`s into presentation; they are never sim input. `NullInput`
polls nothing; the host parses `--input-script` files (`parse_input_script`) and pushes their events.

**Null backends.** Every system seam has a backend that runs with no device: headless window, CPU
reference renderer writing PPM, Null audio sink, `NullXRBackend` producing deterministic stereo from a
scripted head pose. They are not mocks: they are the backends the gates run on, forever.

**LWC seam.** Absolute positions are `WorldPosition` (always `double`). Simulation storage is
`SimScalar`: `float` with `ENGINE_LARGE_WORLD=OFF` (`bounded_fp32`), `double` with
`ENGINE_LARGE_WORLD=ON` (`large_world_64bit`). Extraction subtracts the camera position in double first,
then narrows, so the renderer only ever receives camera-relative float32. Switching the axis is one CMake
option and a rebuild, not a rewrite.

**Sim-vs-render extraction boundary.** `FixedTimestep` steps the sim at `sim_tick_hz` with an
accumulator. After the frame's last tick, `extract_into(world, alpha, camera, snapshot)` reads the
`World` (const), interpolates between the previous and current step by `alpha = accumulator / dt`
(clamped to [0, 1]), converts to camera-relative floats and writes plain draw items into a
`RenderSnapshot`. It never allocates. The camera is a render-time argument, late-latched by the host and
never stored in the `World` or its state hash; a follow camera is `interpolated_position(world, target,
alpha)`, so the target stays fixed on screen at every alpha. The renderer never sees the `World`, and
the sim never waits on the renderer: this is what lets jobs, rollback and a GPU backend arrive later
without touching game code.

## 4. M0 gates

Green-field M0 gates (as `init` writes them): `configure`, `build`, `unit`, `sanitizers`, `replay`,
`asset_lint`, `visual`, plus `xr_stereo` when `xr_mode != none`. Not in M0: `gpu_validation` (no GPU
backend yet; M1 "Platform + HAL bring-up" adds it), `tsan` (M2 "Core runtime" adds the job system),
`perf` (`M_FINAL`). Brown-field M0 is the adoption harness: `configure`, `build`, `unit`, `ratchet`
(`references/brownfield-adoption.md`). Gate definitions live in the target's `scripts/verify.py`.

## 5. Handoff rule

```
python3 scripts/verify.py --milestone M0                  # repeat until exit 0; fix code, never the gate
python3 scripts/architect_ctl.py record-m0 --root .       # add --commit-approved only after approval
```

1. Build M0 until `verify.py --milestone M0` exits 0. Exit 1 is a failing gate: read the
   failing gate's output (`--json-out PATH` keeps a report), fix the cause. Exit 2 is a contract error: run
   `architect_ctl.py validate --root .` first.
2. `record-m0` validates `.engine/evidence/M0.json` against the evidence schema, requires every M0
   gate in `gates_passed` and `tests_failed`, `sanitizer_errors`, `gpu_validation_errors` all 0, then
   commits the tree (`git add -A`, normal commit, hooks run) and records M0 `done` with the commit SHA in
   a second commit of `.engine/milestones.json` + `.engine/progress.md`. Host `commit_policy: ask`
   without `--commit-approved` ⇒ exit 1 "commit approval required", nothing changed. A failing hook
   fails the command; `--no-verify` is never used.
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
  CIEDE2000 colour-difference statistic. Neither is perceptual FLIP; the host probe records whether a FLIP
  CLI exists (`tools.flip_cli`), and no M0 gate depends on it.
- **No jobs, no streaming, no networking.** Single-threaded fixed step; the seams exist so those land
  without moving layers.
- **No real content.** Assets come from `tools/asset-pipeline/procedural_assets.py`; providers bind later
  (`references/capability-and-skill-discovery.md`).
