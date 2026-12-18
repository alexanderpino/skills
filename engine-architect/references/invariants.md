# Architectural Invariants

Every engine designed by `engine-architect` obeys these 8 laws regardless of language, graphics API, or scale tier (`T0` through `T3`). `validate_contract.py` mechanically checks the structural rules encoded in `.engine/profile.json`.

## 1. Strict One-Way Module DAG & Layer Hierarchy

Assign every module in `profile.json` a layer rank `0` through `6`. Dependencies may point strictly downward or sideways within the same layer (`dep.layer <= mod.layer`), never upward and never in cycles.

| Layer | Role | Allowed Examples | Forbidden Dependencies |
| --- | --- | --- | --- |
| `0` | Platform, memory, math, containers, job primitives | `core`, `core_jobs`, `pal` | Any layer `1..6` |
| `1` | RHI / Graphics device, async I/O, low-level net transport | `rhi`, `rhi_fg`, `render2d`, `io` | Game world, physics, editor |
| `2` | Domain subsystems (audio, physics, netcode, streaming, lighting) | `physics`, `audio`, `streaming`, `vsm` | Layer `3` world or `4..6` |
| `3` | Simulation world, ECS/archetypes, scene state, game loop | `sim`, `world`, `scene` | Layer `4..6` |
| `4` | Runtime application composition, platform pump, asset boot | `runtime_app`, `game_app` | Editor UI internals (`6`) |
| `5` | C-ABI / serialization boundary for external tools | `editor_abi`, `debug_ipc` | Never depended on by `0..4` |
| `6` | Out-of-process or modular editor shell / asset browser | `editor_shell`, `editor_ui` | Layers `0..4` directly when `editor == c_abi_external` (`<= 6`, requires at least one Layer-5 dependency) |

Break accidental cycles by introducing handle tables, callback interfaces at lower layers, or ring-buffer command queues rather than merging modules. Confine OS/console/API `#if` switches to Layer 0 (`pal`), Layer 1 (`rhi`), and thin platform adapters (`DirectStorage`/`io_uring` at L2, entrypoints at L4, `dllexport` at L5); never leak platform macros into simulation or gameplay rules.

## 2. DOD Hot Path vs SOLID Cold Path

Mark `hot_path: true` in `modules` for per-frame simulation, culling, physics stepping, and render-submission code.
- **Hot path:** contiguous arrays / SoA layouts, generational handle pools, value structs, batch transforms, zero virtual dispatch or C++ exceptions (`throw`/`try`) per entity.
- **Cold path:** asset importers, save/load codecs, platform wrappers, build tools, and editor UI — use clean interfaces, explicit error types, and readable ownership.

## 3. Fixed-Step Simulation & Determinism Boundary

Keep simulation time stepped at fixed `1 / budgets.sim_hz` intervals (`budgets.sim_hz > 0`) with bounded accumulator catch-up, isolated from variable render delta time and interpolation.
- Any profile enabling `physics != "none"` or `networking != "none"` MUST use `fixed_step` or `bit_exact_rollback` (`determinism != "none"`); only pure non-interactive render/showcase loops without physics or netcode may select `determinism: "none"`.
- When `determinism == "bit_exact_rollback"`: prohibit unordered hash iteration, nondeterministic floating-point contractions across peers, unseeded RNGs, and un-snapshotted state in simulation modules.

## 4. Coordinate Precision & Projection Discipline

Specify handedness, up-axis, and unit scale once in `.engine/architecture.md` and keep them immutable.
- **2D (`dimension: "2d"`):** define pixel-to-world scale, Y-axis convention, and integer snap rules (pixel-art vs subpixel camera) before asset layout.
- **2.5D (`dimension: "2.5d"`):** freeze 3D handedness/up-axis AND `pixels_per_unit` + bottom-center billboard anchor; mandate Reverse-Z `[1..0]` on perspective HD-2D cameras, or explicit near/far depth-bias rules on orthographic/oblique cameras to prevent ground-decal Z-fighting.
- **3D (`dimension: "3d"`):** mandate **Reverse-Z** floating-point depth (`near -> 1.0`, `far -> 0.0` or infinite far) so floating-point precision balances across distance orders of magnitude.
- **Open World (`large_world_coords: true`):** store world coordinates at double precision (or 64-bit sector + local float offset) on CPU; subtract camera origin before packing `float32` transforms/motion vectors for GPU, while keeping persistent physics bodies in `JPH_DOUBLE_PRECISION` (`RVec3`) or discrete sector shifts rather than per-frame physics coordinate rebasing.

## 5. Explicit Memory Ownership & Zero Hot-Path Heap Allocations

Require `budgets.hot_path_allocs_per_frame == 0` and mark at least one Layer `0..3` simulation or rendering module `hot_path: true`. Isolate general heap allocation strictly to cold load/level-transition/resize/arena-backing boundaries outside per-frame ticks.

## 6. Headless Deterministic CI Seam

Every milestone (`milestones[*]`) must define >= 1 runnable headless verification command (`headless_gates`) that exits 0/non-zero without human visual inspection or interactive windows. Even `T0` engines separate `sim` from window/swapchain presentation so simulation and render-pass graph compilation test headlessly on CI.

## 7. Explicit Editor & Tooling Boundary

Never weave editor gizmos, serialization reflection, or asset importers into hot simulation loops:
- `hot_reload_data`: keep hot asset/data file watchers and reloaders at **Layer 4** (`zero` ImGui overlays or Layers `0..3` leaks), applying reloads cleanly between ticks via command buffers.
- `embedded_debug_ui`: place ImGui debug overlays strictly at **Layer 4** (isolating `editor` in a dedicated Layer-4 `editor_app` target at `T2`/`T3` so shippable `runtime_app` compiles zero editor UI; never inside Layers `0..3`).
- `c_abi_external`: layer-6 editor communicates strictly with layer-5 ABI (`editor_abi`) using opaque handles and versioned POD structs — zero direct links to layers `0..4`.
- **In-game HUD/UI:** render player HUD and menus from Layer 4 using read-only simulation snapshots or command buffers, keeping game UI distinct from `embedded_debug_ui` developer tools.

## 8. Explicit Frame, Memory & Streaming Budgets

Assign concrete numbers in `budgets` (`frame_time_ms`, `sim_hz`, `ram_mb`, `vram_mb`, `streaming_io_mb_s`) and map each active capability to a named module owner in `modules` and delivery slice in `milestones`. An unowned subsystem guarantees scope drift and frame-time bankruptcy. Instrument CPU/GPU frame scopes and timestamp queries from M1 to verify budgets (`references/3d-aa-patterns.md` covers `T2`/`T3` offline asset cooking).
