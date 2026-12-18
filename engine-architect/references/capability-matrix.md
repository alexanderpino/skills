# Capability Matrix & Stack Defaults

Model every project using two orthogonal axes in `.engine/profile.json`: `goal_lens` and `tier_anchor` plus individual `capabilities` toggles. Never treat a tier anchor as an all-or-nothing bundle.

## 1. Goal Lens

| `goal_lens` | Primary Optimization | Pruning Rule |
| --- | --- | --- |
| `ship_game` | Minimize calendar risk and subsystem surface area to ship a playable game | Prune every capability not required by the core gameplay loop or M0–M1 vertical slices |
| `engine_rd` | Prove a deep technical vertical slice (including solo 2027 AAA rendering or streaming) | Keep deep target capabilities at full fidelity; prune unrelated production systems (`physics`, `networking`, `audio`, `editor`) to `"none"` |

## 2. Tier Anchors (`tier_anchor`)

Start from the closest baseline, then toggle individual keys in `capabilities`:

| Capability Key | `T0_minimal_2d` | `T1_modern_2d` | `T2_modern_3d_aa` | `T3_2027_3d_aaa` |
| --- | --- | --- | --- | --- |
| `dimension` | `2d` | `2d` or `2.5d` | `3d` | `3d` |
| `rendering_pipeline` | `sprite_batch` | `2d_lit` | `forward_plus` / `deferred_pbr` | `gpu_driven_visbuffer` |
| `meshlets` | `false` | `false` | `false` | `true` |
| `virtual_shadow_maps` | `false` | `false` | `false` | `true` |
| `rtgi` | `none` | `none` | `none` | `software` / `hardware` |
| `pbr_materials` | `false` | `false` | `true` | `true` |
| `upscaling_seam` | `none` | `none` | `taa` | `temporal_neural` |
| `world_scale` | `single_screen` | `level_load` | `chunked` | `open_world` |
| `streaming` | `false` | `false` | `false` / `true` | `true` |
| `large_world_coords` | `false` | `false` | `false` | `true` |
| `threading` | `single_thread` | `single_thread` | `worker_pool` | `fiber_dag` |
| `physics` | `aabb_grid` | `2d_rigid` | `3d_rigid` | `3d_rigid` |
| `water_terrain_seam` | `none` | `none` | `none` / `heightfield` | `water_and_terrain` |
| `determinism` | `fixed_step` | `fixed_step` | `fixed_step` | `fixed_step` |
| `networking` | `none` | `none` | `none` / `coop_relay` / `client_server` | `none` / `coop_relay` / `client_server` |
| `audio` | `basic_mixer` | `basic_mixer` | `spatial_bus` | `spatial_bus` |
| `editor` | `hot_reload_data` | `embedded_debug_ui` | `embedded_debug_ui` / `c_abi_external` | `c_abi_external` |

## 3. Canonical Additive Cost Table (`cost_pm`)

`validate_contract.py` sums this exact table to enforce feasibility gates. Sum every matching line item (one entry per category):

| Category | Exact `cost_pm` (1 veteran dev) | Required Coupling & Notes |
| --- | --- | --- |
| `dimension` base | `2d`: `0.15` \| `2.5d`: `0.7` \| `3d`: `2.0` | Baseline coordinate, transform, input/UI framing, and camera setup |
| `rendering_pipeline` | `sprite_batch`: `0.1` (`+0.35` if non-`sdl_renderer` GPU pipeline) \| `2d_lit`: `1.0` \| `forward_plus`: `2.5` \| `deferred_pbr`: `3.0` \| `gpu_driven_visbuffer`: `4.5` \| `custom_renderer`: `3.5` | `custom_renderer` covers voxel raymarchers / path tracers (requires `rendering` or `stack` ADR) |
| `meshlets` | `true`: `+2.0` | Requires 3D, bindless resources, two-phase HZB cull (`gpu_driven_visbuffer`/`deferred_pbr`/`custom_renderer`) |
| `virtual_shadow_maps` | `true`: `+2.5` | Requires 3D (or `2.5d` with accepted `rendering` ADR); physical page cache budgeted in `vram_mb` |
| `rtgi` | `software`: `+3.5` \| `hardware`: `+5.5` | Requires 3D (or `2.5d` `software` with `rendering` ADR) + temporal accumulation/denoising budget |
| `pbr_materials` | `true`: `+1.0` | Requires 3D or `2.5d` lit 3D geometry; delegates BRDF/OpenPBR/MaterialX math to `physically-based-rendering` |
| `upscaling_seam` | `taa`: `+0.5` \| `temporal_neural`: `+1.25` | `2.5D` lit / `3D` only (`2d` rejects `upscaling_seam != "none"`): jittered projection (Reverse-Z or `[0..1]` ortho), input-res closest-depth dilated MVs, reactive mask (`temporal_neural` `2.5D` lit / `3D` only) |
| `streaming` / `open_world` | `2d`/`2.5d` chunk streaming: `+1.5` \| `3d` discrete `chunked` streaming: `+2.5` \| any `open_world`: `+6.0` | Requires `threading != single_thread`; `open_world` adds `large_world_coords: true` and `streaming_io_mb_s > 0` |
| `large_world_coords` | `true`: `+1.5` | GPU camera-relative rebasing + double physics seam (see Law 4 in `references/invariants.md`) |
| `threading` | `single_thread`: `0.0` \| `worker_pool`: `+0.5` \| `fiber_dag`: `+2.5` | Counter-gated task graph + fiber-local scratch arenas (ban `thread_local` across yields) for `fiber_dag` |
| `physics` | `none`: `0.0` \| `aabb_grid`: `+0.05` \| `2d_rigid`: `+0.6` \| `3d_rigid`: `+2.0` | Box2D v3/Jolt seam; `physics != none` requires `determinism != none` |
| `water_terrain_seam` | `heightfield`: `+1.25` \| `water_and_terrain`: `+3.0` | Delegates heightfield/wave/shallow-water to `gaia` |
| `determinism` | `none`: `0.0` \| `fixed_step`: `0.0` \| `bit_exact_rollback`: `+1.5` | Snapshot arena + libm/FMA isolation; `2d_rigid`/`3d_rigid` + rollback requires determinism ADR |
| `networking` | `none`: `0.0` \| `coop_relay`: `+2.0` \| `client_server`: `+5.0` \| `deterministic_rollback`: `+2.5` | Rollback requires `determinism == bit_exact_rollback`; `networking != none` requires `determinism != none` |
| `audio` | `none`: `0.0` \| `basic_mixer`: `+0.05` \| `spatial_bus`: `+1.25` | Threaded DSP mixer / spatial attenuation bus |
| `editor` | `none`: `0.0` \| `hot_reload_data`: `+0.05` \| `embedded_debug_ui`: `+0.75` \| `c_abi_external`: `+4.5` | `embedded_debug_ui` lives at Layer 4; `c_abi_external` requires Layer 5 ABI + Layer 6 shell |
| Multi-backend RHI / Console | 2+ distinct backends (`vulkan`/`dx12`/`metal`/`wgpu`/`sdl_gpu`): `+2.0` \| `console` target: `+3.0` | Accounts for dual backend RHI validation, PSO pipelines, and console certification/SDKs |
| AAA Integration Multiplier | `* 1.35` when `>= 4` T3 pillars (`gpu_driven_visbuffer`, `meshlets`, `virtual_shadow_maps`, `rtgi`, `open_world`, `fiber_dag`, `c_abi_external`) or `open_world` + `>= 2` rendering pillars | Captures DDC/asset cooking, PSO pre-warming, profiling, and cross-system soak integration |

*Example: a minimal `T0` 2D jam engine (`2d` `0.15` + `sdl_renderer` `sprite_batch` `0.1` + `aabb_grid` `0.05` + `basic_mixer` `0.05` + `hot_reload_data` `0.05`) totals `0.40 pm`.*

## 4. Concrete Stack Defaults & ADR Rules

Default to the tier stack below unless `--probe-host`, target platforms, or team expertise dictate otherwise:

| Stack Slot | `T0` / `T1` Default (2D) | `T2` Default (3D AA) | `T3` Default (2027 AAA) | Common ADR Exit Ramps |
| --- | --- | --- | --- | --- |
| `language` | `c++23` | `c++23` | `c++23` | `rust`, `zig`, `c#` (native/sim boundary) |
| `build_system` | `cmake` + `ninja` | `cmake` + `ninja` | `cmake` + `ninja` | `cargo`, `zig build`, `meson`, `msbuild` |
| `graphics_api` | `sdl_renderer` (shaderless) / `sdl_gpu` | `vulkan` / `dx12` / `sdl_gpu` | `vulkan` / `dx12` | `wgpu`, `webgpu` (Web), `metal` (Apple) |
| `shader_language` | `none` (`sdl_renderer` only) \| `hlsl` / `slang` (`sdl_gpu` via `SDL_shadercross`) | `slang` | `slang` | `wgsl` (WebGPU), `hlsl` + `dxc` (`sdl_gpu`: compiled VS/FS/CS shaders, read-only VS/FS `t`/`s`, `space0..3`, zero push constants; Slang DXIL/WGSL rules in `engine-builder` `rendering-2d-3d-traps.md`) |
| `windowing` | `sdl3` | `sdl3` | `sdl3` | `glfw`, `winit`, platform native |
| `physics` | `custom_aabb` / `box2d` | `jolt` | `jolt` | `rapier`, `physx`, deterministic fixed-point |
| `audio` | `miniaudio` | `miniaudio` / `soloud` | `wwise` / `fmod` / `miniaudio` | Custom DSP bus, `kira` |
| `ecs_or_world` | `flat_arrays` / `slot_map` | `flecs` / `entt` / `archetype_ecs` | `archetype_ecs` | `hecs`/`bevy_ecs`, sparse sets |
| `editor_strategy` | `data_hot_reload` / `imgui` | `imgui` / `c_abi_external` | `out_of_process_c_abi` | WebSocket/IPC inspector, headless JSON tools |

**Mechanical ADR rules enforced by `validate_contract.py`:**
- Languages outside `c++` / `cpp` / `c++20` / `c++23` / `c++26` require an `accepted` ADR (`topic: "stack"`) with a non-placeholder `## Exit Ramp`.
- `capabilities.rendering_pipeline == "custom_renderer"` requires an `accepted` ADR (`topic: "rendering"` or `"stack"`).
- Any `feasibility.verdict == "acknowledged_risk"` requires `scope_adr` pointing to an `accepted` ADR (`topic: "scope"`).
- Platform/stack coherence: single-backend `dx12`/`d3d12` requires only `windows`/`console` targets; single-backend `metal` requires only `macos`/`mobile`/`xr`; Web-only forbids `vulkan`/`dx12`/`metal`.
- Modern capability boundaries: `sdl_renderer` requires `sprite_batch` + `shader_language: "none"` (no `2d_lit`, `pbr_materials`, `upscaling_seam`, or shaders); ANY programmable GPU backend (`sdl_gpu`, `vulkan`, `dx12`, `metal`, `wgpu`, `webgpu`, `opengl`, `webgl*`, console APIs) or `2d_lit`/`3d`/lit `2.5d` requires `shader_language != "none"`; `2d` rejects `upscaling_seam != "none"` and `water_terrain_seam != "none"`; `single_screen` rejects `streaming: true`; `sdl_gpu`, `webgpu`, and `wgpu` on `"web"` reject `gpu_driven_visbuffer`, `meshlets`, and `rtgi == "hardware"`; `2d_rigid`/`3d_rigid` + `bit_exact_rollback` requires an accepted determinism (`architecture`/`physics`) ADR.

## 5. Legacy Training-Data Traps (Reject by Default)

Models reflexively suggest high-frequency legacy defaults from older tutorials. Reject these by default unless an accepted ADR proves hardware/platform necessity, and probe local SDKs via `--probe-host` instead of pinning patch versions:

| Legacy Default (Training-Data Gravity) | Modern Default (2026–2027) | Enforcement / ADR Rule |
| --- | --- | --- |
| OpenGL 3.3/4.6, GLAD/GLEW, raw DX11 | `SDL_GPU`, Vulkan 1.3+ dynamic rendering, DX12 Enhanced Barriers, WebGPU | Legacy `opengl`/`dx11`/`webgl` requires `stack` or `rendering` ADR |
| Hand-rolled GLSL `#ifdef` ubershaders | `Slang` (or DXC HLSL SM 6.6+) | Legacy `glsl` requires `stack` or `rendering` ADR |
| Standard `[0..1]` depth buffer | Reverse-Z `[1..0]` floating-point depth | Enforced in 3D via `references/invariants.md` |
| Per-draw descriptors + CPU frustum loops (`T3`) | Bindless descriptor indexing + 2-phase GPU HZB culling | Enforced at `T3` via `references/2027-aaa-patterns.md` |
| Shimmering Cascaded Shadow Maps (`T3`) | Virtual Shadow Maps (VSM) at `T3` | Default in `T3` anchor; CSM at `T3` needs justification |
| OOP `GameObject` inheritance + `shared_ptr` + `virtual Update()` | Flat arrays / generational handles / DOD hot path | Enforced via `hot_path: true` + `references/invariants.md` |
| `Bullet` / `PhysX 3` / legacy `Box2D v2` (`box2d/b2_world.h`) | `Jolt` (3D) / `Box2D v3` (2D) | Legacy `bullet`/`physx3`/`box2d_v2` requires `physics`/`stack` ADR |
| Legacy `SDL2` (`<SDL2/SDL.h>`) when `windowing: "sdl3"` | `SDL3` (`<SDL3/SDL.h>`, `SDL_GPU` / `SDL_Renderer`) | `verify_milestone.py --check-hygiene` flags `<SDL2/SDL.h>` unless ADR approved |
| Ad-hoc `std::thread` + mutex locks per system | Work-stealing `worker_pool` / `fiber_dag` + frame arenas | Zero hot-path locks; `validate_contract.py` enforces `threading` |
| Raw `float32` world coords in large worlds | Camera-relative LWC (`double`/sector + local `float32`) | Required whenever `world_scale == "open_world"` |
