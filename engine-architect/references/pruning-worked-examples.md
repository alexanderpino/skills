# Pruning worked examples: remove, downshift, switch, conflict

Every profile starts from the same 36-module superset in
`assets/catalog/engine-reference-architecture.json`. Pruning does four things, in this order:

1. **Switch** the axes (`determinism`, `world_scale`, `xr_mode`, `net_model`, `dimensionality`,
   `scale_tier`, and the measured `performance.content_residency`). Axes are not removable
   modules: they change the rules for every module that stays (strict FP everywhere, 64-bit
   positions in physics and streaming, XR owning the frame loop).
2. **Remove** modules whose rules do not keep them (`crossed_off`, or `seam_only` when the M0
   skeleton already holds the seam and its Null backend).
3. **Downshift** every kept module to its effective default for the tier and genre: the smallest
   implementation that meets the budget, never the AAA one minus features.
4. **Detect conflicts**: the maximal design is not self-consistent; contradictions stop the
   autonomous path (ADR or `co_architect`).

All numbers below are real `scripts/architect_ctl.py infer` output; the unit tests in
`scripts/tests/test_architect_ctl.py` (`CatalogPruningTests`) pin them.

## 1. Pac-Man-style maze arcade game

Prompt: "Pac-Man style maze arcade game". Genre `2d_arcade`, `tier1_indie`, `2d`,
`replay_same_binary`, `bounded_fp32`, `xr_mode none`, net `none`.
Content: 1 level × ~4 MB = 4 MB against half of 1024 MB → **`resident`**.

| Step | Result |
| --- | --- |
| Removed (14) | `jobs`, `streaming`, `physics`, `vfx`, `net`, `online`, `media`, `scripting`, `editor`, `gpu_driven_culling`, `work_graphs`, `virtual_geometry`, `motion_matching`, `server_meshing` |
| Seam only (1) | `xr` (the M0 seam stays compiled, nothing more is built) |
| Kept (21) | platform, core, memory, math, io, input, audio, rhi, shaders, renderer, renderer_features, assets, animation, ui, ecs, sim, camera, ai, tools, game, verification |
| Conflicts | none |

Kept does not mean big. The effective defaults:

| Module | Pac-Man default | Open-world default (same module) |
| --- | --- | --- |
| rhi | SDL_GPU | own capability-queried HAL over D3D12 + Vulkan + Metal |
| renderer | sprite batcher, fixed pass list, no frame graph (`built_by` rendering) | frame graph on the own HAL, aliasing, multi-queue |
| ecs | flat SoA arrays per entity kind | 16 KB-chunk archetype ECS |
| io | load everything at startup, synchronous | VFS + async reads, DirectStorage packs |
| assets | PNG atlases, WAV/OGG, JSON levels | glTF, KTX2, MaterialX, DirectStorage packs |
| tools | atlas packer + audio converter | KTX2 + meshoptimizer cook CLI |
| ai | grid A* or one flow field (ghost targeting) | tiled navmesh with streaming + behavior trees |
| audio | miniaudio high-level engine | own DSP DAG (HRTF, ambisonics, occlusion) |

Milestones: no job system, physics, frame-graph or networking milestone is generated.
`M2` builds allocators and asserts with a single-threaded frame loop; `math` is built inside
the World milestone; the slice is a maze, four grid-pathing chasers and a 3-minute replay hash.

## 2. 2D platformer with 40 levels

Content: 40 levels × ~40 MB = 1600 MB, more than half of 1024 MB; one level fits →
**`per_level`**. `streaming` is kept, but downshifted to "per-level load and unload behind a
loading screen (no cells, no background I/O while playing)"; `io` becomes synchronous level loads.
The World milestone gains "level load/unload with a test that the resident set after unload
equals the pre-load set". The same platformer with 3 levels is `resident`: no streaming module.

The trigger is the memory budget, not the genre: a "puzzle game" with 30 levels of hand-painted
4K textures is `per_level` too.

## 3. Open-world VR crime game, PCVR only (tier3, team of 200)

Switches on: `xr_mode pcvr_openxr`, `world_scale large_world_64bit`, residency `streamed`,
`scale_tier tier3_aaa`. Removed: only `net`, `online`, `server_meshing` (33 kept).
The XR switch tightens kept modules instead of adding a module:

- Forward+ with MSAA 4x and multiview; frame budget 11.11 ms at 90 Hz; late-latched poses,
  motion-to-photon under 20 ms; the `xr_stereo` gate joins every milestone.
- Streaming never blocks a frame: late data shows a lower LOD; decompress and upload run inside a
  fixed per-frame I/O budget; prefetch follows head pose and velocity, not only player position.
- The world switch: 64-bit `WorldPosition`, camera-relative float upload, physics and navigation
  in rebased local frames.

The flat open-world RPG keeps the same modules but carries none of the XR constraints: the axis,
not a module list, is the difference.

## 4. Open-world VR for PCVR and a standalone headset: conflict

Adding a standalone target sets `xr_mode standalone_mobile_openxr` (the strictest target wins).
`infer` reports:

```text
xr_mode=standalone_mobile_openxr requires performance.content_residency ne streamed
xr_mode=standalone_mobile_openxr requires scale_tier lte tier2_aa
```

A tile-based mobile GPU at 72–120 Hz within about 2 GB cannot carry tier3 open-world streaming.
The architect does not resolve this silently. It offers, in `co_architect` or an ADR:
(a) drop the standalone target and stay PCVR-only (section 3); (b) keep standalone, cut content
density to `per_level` areas at tier2; (c) ship standalone later through `extend`.

## 5. Re-checking the assumption

`content_estimate_mb` and `level_estimate_mb` are assumptions from the prompt and genre, recorded
in the pruning ADR. Once cooked content exists, `engine-builder` compares the size of
`assets/cooked/` with half of `memory_budget_mb`: when the game outgrows its residency, the fix is
`extend` plus a superseding ADR (per-level loading first, cell streaming only when one level no
longer fits), never a silent rewrite.
